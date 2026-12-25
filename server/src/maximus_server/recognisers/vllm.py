"""A streaming speech model served by vLLM, over its ``/v1/realtime`` WebSocket.

The messages are those of vLLM 0.35.0. Each utterance has a connection of its own, so that they can overlap
and none can get the words of another. vLLM writes text only at the end of what it wrote before.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator, Mapping
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from . import RecogniserError

SAMPLE_RATE = 16_000
OPEN_SECONDS = 3.0
CLOSE_SECONDS = 2.0
#: From the end of the speech to its last word, and for each piece of sound to be taken. One that is stuck
#: can keep its connection open for ever.
STUCK_SECONDS = 5.0
#: Of one utterance. Nobody says that much in one breath, so the model is repeating itself.
MOST_CHARACTERS = 20_000
#: The kinds of errors that vLLM reports. Anything else it sends could hold the words of the person.
CODES = frozenset(
    [
        "invalid_audio",
        "invalid_event",
        "invalid_json",
        "invalid_language",
        "model_not_found",
        "model_not_validated",
        "processing_error",
        "unknown_event",
    ]
)
#: ``websockets`` writes the key and the words of the person to its log when somebody turns on debugging.
_WIRE = logging.getLogger("maximus.recogniser.wire")
_WIRE.setLevel(logging.WARNING)


class _Connect(connect):
    """Goes to the address that the operator gave, and to no other one."""

    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


class VllmRecogniser:
    """See :class:`~maximus_server.recognisers.Recogniser`. ``base_url`` ends in ``/v1``."""

    sample_rate = SAMPLE_RATE

    def __init__(self, model: str, base_url: str, *, key: str | None = None) -> None:
        self.name = f"vllm:{model}"
        scheme, _, rest = base_url.rstrip("/").partition("://")
        self.url = f"{'wss' if scheme.lower() in ('https', 'wss') else 'ws'}://{rest}/realtime"
        self._model = model
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._closing: frozenset[asyncio.Task[None]] = frozenset()

    async def hear(self, sound: AsyncIterable[bytes]) -> AsyncGenerator[str, None]:
        """See :class:`~maximus_server.recognisers.Recogniser`."""
        pieces = (piece async for piece in sound if piece)  # vLLM refuses an empty one
        first = await anext(pieces, None)
        if first is None:
            return
        connection = await self._open()
        all_sent = asyncio.Event()
        sending = asyncio.create_task(self._send(connection, first, pieces, all_sent))
        leaving = asyncio.create_task(_leave_if_stuck(connection, all_sent))
        text = ""
        try:
            async for event in _events(connection):
                match event.get("type"):
                    case "transcription.delta":
                        if added := _text(event, "delta"):
                            text += added
                            if len(text) > MOST_CHARACTERS:
                                raise RecogniserError("the recogniser wrote far too much")
                            yield text.strip()
                    case "transcription.done":
                        whole = _text(event, "text")
                        if not all_sent.is_set():
                            raise RecogniserError("the recogniser stopped before the sound had ended")
                        if whole.strip() != text.strip():  # a "but do not" may be missing
                            raise RecogniserError("the last text is not the one that was written")
                        yield text.strip()
                        return
                    case "error":
                        raise RecogniserError(f"the recogniser reported {_code(event)}")
            if sending.done() and not sending.cancelled() and (fault := sending.exception()) is not None:
                raise fault  # that is why the connection is gone
            if leaving.done():
                raise RecogniserError("the recogniser did not finish after the end of the speech")
            raise RecogniserError("the connection to the recogniser ended before the text did")
        finally:
            sending.cancel()
            leaving.cancel()
            self._close(connection)  # first, because whoever gives up on this may cancel the next line
            await asyncio.gather(sending, leaving, return_exceptions=True)

    async def _open(self) -> ClientConnection:
        try:
            return await _Connect(
                self.url,
                additional_headers=self._headers,
                proxy=None,  # one that is set for something else must not get the sound or the key
                compression=None,
                logger=_WIRE,
                open_timeout=OPEN_SECONDS,
                close_timeout=CLOSE_SECONDS,
            )
        except InvalidStatus as refused:
            raise RecogniserError(f"the recogniser answered {refused.response.status_code}") from None
        except (OSError, TimeoutError, WebSocketException) as error:
            raise RecogniserError(f"cannot reach the recogniser: {type(error).__name__}") from None

    async def _send(
        self,
        connection: ClientConnection,
        first: bytes,
        pieces: AsyncIterator[bytes],
        all_sent: asyncio.Event,
    ) -> None:
        async def tell(kind: str, **fields: Any) -> None:
            async with asyncio.timeout(STUCK_SECONDS):
                await connection.send(json.dumps({"type": kind, **fields}))

        async def append(piece: bytes) -> None:
            await tell("input_audio_buffer.append", audio=base64.b64encode(piece).decode("ascii"))

        try:
            await tell("session.update", model=self._model)
            await tell("input_audio_buffer.commit")  # starts writing, before there is any sound
            await append(first)
            async for piece in pieces:
                await append(piece)
            all_sent.set()
            await tell("input_audio_buffer.commit", final=True)
        except ConnectionClosed:
            return  # whoever reads the answers finds that out too
        except TimeoutError:
            connection.transport.abort()
            raise RecogniserError("the recogniser does not take the sound") from None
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


def _text(event: Mapping[str, Any], name: str) -> str:
    text = event.get(name)
    if not isinstance(text, str):
        raise RecogniserError("cannot read the answer of the recogniser")
    return text


def _code(event: Mapping[str, Any]) -> str:
    """The kind of error. The message of it could hold anything."""
    code = event.get("code")
    return code if isinstance(code, str) and code in CODES else "an error"
