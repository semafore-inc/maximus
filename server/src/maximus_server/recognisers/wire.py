"""What all recognisers behind a WebSocket share.

Each utterance has a connection of its own, with sound going out while text comes in. So utterances can
overlap, and none can get the words of another.
"""

from __future__ import annotations

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator, Mapping
from contextlib import aclosing
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from . import RecogniserError, Spoken
from .beside import Beside, Door

SAMPLE_RATE = 16_000
OPEN_SECONDS = 3.0
CLOSE_SECONDS = 2.0
#: From the end of the speech to its last word, and for each piece of sound to be taken. One that is stuck
#: can keep its connection open for ever. semafore stops waiting after 5 s, and then nobody would hear why.
STUCK_SECONDS = 4.0
#: Of one utterance. Nobody says that much in one breath, so the model is repeating itself.
MOST_CHARACTERS = 20_000
#: The kinds of errors that vLLM and NeMo-Speech.cpp report. Anything else could hold words of the person.
CODES = frozenset(
    [
        "internal_error",
        "invalid_argument",
        "invalid_audio",
        "invalid_event",
        "invalid_json",
        "invalid_language",
        "model_not_found",
        "model_not_validated",
        "processing_error",
        "resource_exhausted",
        "streaming_unsupported",
        "unavailable",
        "unknown_event",
    ]
)
#: ``websockets`` writes the key and the words of the person to its log when somebody turns on debugging.
_WIRE = logging.getLogger("maximus.recogniser.wire")
_WIRE.setLevel(logging.WARNING)
#: Times and nothing else, as from the rest of the server.
_SPEED = logging.getLogger("maximus.speed")


class Stuck(RecogniserError):
    """It is there, but does nothing."""


class _Sent:
    """How much sound the recogniser has got."""

    def __init__(self) -> None:
        self.all = asyncio.Event()
        self.seconds = 0.0
        self.at = 0.0  #: When that was all, on the loop's clock.

    def add(self, piece: bytes) -> None:
        self.seconds += len(piece) / 2 / SAMPLE_RATE

    def end(self) -> None:
        self.at = asyncio.get_running_loop().time()
        self.all.set()


class _Connect(connect):
    """Goes to the address that the operator gave, and to no other one."""

    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


class Writing(ABC):
    """The text of one utterance, as it is put together from what the recogniser says."""

    text = ""
    #: The words of the text with their times, as in :class:`Spoken`, if the recogniser tells them.
    words: tuple[tuple[str, float, float], ...] = ()
    over = False  #: Whether this was the last of it.

    @abstractmethod
    def take(self, event: Mapping[str, Any], *, all_sent: bool) -> bool:
        """Reads one event. Whether the text is to be told."""


class Realtime(ABC):
    """See :class:`~maximus_server.recognisers.Recogniser`. ``base_url`` ends in ``/v1``."""

    sample_rate = SAMPLE_RATE
    path = ""

    def __init__(
        self, name: str, base_url: str, *, key: str | None = None, beside: Beside | None = None
    ) -> None:
        """``beside`` is a program that this server started. Each start of it has its own address and key."""
        self.name = name
        self._beside, self._url, self._key = beside, base_url, key
        self._closing: frozenset[asyncio.Task[None]] = frozenset()

    @abstractmethod
    def _writing(self) -> Writing:
        """A new text."""

    @abstractmethod
    async def _begin(self, connection: ClientConnection) -> None:
        """What is said before the sound."""

    @abstractmethod
    async def _piece(self, connection: ClientConnection, piece: bytes) -> None:
        """Sends some sound, which is never empty."""

    @abstractmethod
    async def _end(self, connection: ClientConnection) -> None:
        """Says that this was all the sound."""

    async def hear(self, sound: AsyncIterable[bytes]) -> AsyncGenerator[str | Spoken, None]:
        """See :class:`~maximus_server.recognisers.Recogniser`."""
        try:
            async with aclosing(self._hear(sound)) as texts:
                async for text in texts:
                    yield text
        except Stuck:
            if self._beside is not None:
                self._beside.was_stuck()
            raise

    async def _hear(self, sound: AsyncIterable[bytes]) -> AsyncGenerator[str | Spoken, None]:
        pieces = (piece async for piece in sound if piece)  # vLLM refuses an empty one
        first = await anext(pieces, None)
        if first is None:
            return
        connection = await self._open()
        sent = _Sent()
        sending = asyncio.create_task(self._send(connection, first, pieces, sent))
        leaving = asyncio.create_task(_leave_if_stuck(connection, sent.all))
        writing = self._writing()
        try:
            async for event in _events(connection):
                if event.get("type") == "error":
                    raise RecogniserError(f"the recogniser reported {_code(event)}")
                told = writing.take(event, all_sent=sent.all.is_set())
                if len(writing.text) > MOST_CHARACTERS:
                    raise RecogniserError("the recogniser wrote far too much")
                if told:
                    text = writing.text.strip()
                    yield Spoken(text, writing.words) if writing.words else text
                if writing.over:
                    if self._beside is not None:
                        self._beside.was_heard()
                    _tell_times(writing, sent)
                    return
            if sending.done() and not sending.cancelled() and (fault := sending.exception()) is not None:
                raise fault  # that is why the connection is gone
            if leaving.done():
                raise Stuck("the recogniser did not finish after the end of the speech")
            raise RecogniserError("the connection to the recogniser ended before the text did")
        finally:
            sending.cancel()
            leaving.cancel()
            self._close(connection)  # first, because whoever gives up on this may cancel the next line
            await asyncio.gather(sending, leaving, return_exceptions=True)

    async def _open(self) -> ClientConnection:
        door = await self._beside.ready() if self._beside is not None else None
        url, key = (door.url, door.key) if door is not None else (self._url, self._key)
        try:
            connection = await _Connect(
                self.address(url),
                additional_headers={"Authorization": f"Bearer {key}"} if key else {},
                proxy=None,  # one that is set for something else must not get the sound or the key
                compression=None,
                logger=_WIRE,
                open_timeout=OPEN_SECONDS,
                close_timeout=CLOSE_SECONDS,
            )
        except TimeoutError:
            raise Stuck("the recogniser does not answer") from None
        except (OSError, WebSocketException) as error:
            if door is not None and self._beside is not None:
                self._beside.give_up(door)  # ours would have let us in, and whoever it was may have the key
            if isinstance(error, InvalidStatus):
                raise RecogniserError(f"the recogniser answered {error.response.status_code}") from None
            raise RecogniserError(f"cannot reach the recogniser: {type(error).__name__}") from None
        try:
            # Before any sound goes out and any word counts.
            if door is not None and not await self._is_ours(door, connection):
                raise RecogniserError("another program answered in the place of the recogniser")
        except BaseException:  # also if the person presses Stop just now
            connection.transport.abort()
            raise
        return connection

    def address(self, base_url: str) -> str:
        """Where to connect to."""
        scheme, _, rest = base_url.rstrip("/").partition("://")
        return f"{'wss' if scheme.lower() in ('https', 'wss') else 'ws'}://{rest}{self.path}"

    async def _is_ours(self, door: Door, connection: ClientConnection) -> bool:
        return self._beside is not None and await asyncio.to_thread(
            self._beside.holds, door, connection.local_address[1]
        )

    async def _send(
        self,
        connection: ClientConnection,
        first: bytes,
        pieces: AsyncIterator[bytes],
        sent: _Sent,
    ) -> None:
        try:
            async with asyncio.timeout(STUCK_SECONDS):
                await self._begin(connection)
                await self._piece(connection, first)
            sent.add(first)
            async for piece in pieces:
                async with asyncio.timeout(STUCK_SECONDS):
                    await self._piece(connection, piece)
                sent.add(piece)
            sent.end()
            async with asyncio.timeout(STUCK_SECONDS):
                await self._end(connection)
        except ConnectionClosed:
            return  # whoever reads the answers finds that out too
        except TimeoutError:
            connection.transport.abort()
            raise Stuck("the recogniser does not take the sound") from None
        except Exception:
            connection.transport.abort()  # or the reader would wait for an answer to half a sentence
            raise

    def _close(self, connection: ClientConnection) -> None:
        """Says goodbye without making the words wait for it."""
        closing = asyncio.create_task(connection.close())
        self._closing = self._closing | {closing}
        closing.add_done_callback(self._closed)

    def _closed(self, closing: asyncio.Task[None]) -> None:
        self._closing = self._closing - {closing}


async def _leave_if_stuck(connection: ClientConnection, all_sent: asyncio.Event) -> None:
    """Hangs up some time after the end of the speech. Whoever has the last word by then cancels this."""
    await all_sent.wait()
    await asyncio.sleep(STUCK_SECONDS)
    connection.transport.abort()


def _tell_times(writing: Writing, sent: _Sent) -> None:
    """The recogniser's own time, and all since the last word, with the silence that ends the speech."""
    if not writing.text.strip():
        return
    own = asyncio.get_running_loop().time() - sent.at
    since = (
        f"{(own + max(0.0, sent.seconds - writing.words[-1][2])) * 1000:.0f} ms"
        if writing.words
        else "unknown"
    )
    _SPEED.info(
        "the finished text of %.1f s of sound: %.0f ms after its end, %s after the last word",
        sent.seconds,
        own * 1000,
        since,
    )


async def _events(connection: ClientConnection) -> AsyncIterator[Mapping[str, Any]]:
    """What the recogniser says, until the connection ends in whatever way."""
    while True:
        try:
            raw = await connection.recv()
        except ConnectionClosed:
            return
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError):
            event = None
        if not isinstance(event, Mapping):
            raise RecogniserError("cannot read the answer of the recogniser")
        yield event


async def tell(connection: ClientConnection, kind: str, **fields: Any) -> None:
    """Sends one message."""
    await connection.send(json.dumps({"type": kind, **fields}))


def text_of(event: Mapping[str, Any], name: str) -> str:
    """A text in an event."""
    text = event.get(name)
    if not isinstance(text, str):
        raise RecogniserError("cannot read the answer of the recogniser")
    return text


def _code(event: Mapping[str, Any]) -> str:
    """The kind of error. The message of it could hold anything."""
    about = event.get("error")
    code = about.get("code") if isinstance(about, Mapping) else event.get("code")
    return code if isinstance(code, str) and code in CODES else "an error"


def too_soon() -> RecogniserError:
    """For an end that came while there was still sound to send."""
    return RecogniserError("the recogniser stopped before the sound had ended")
