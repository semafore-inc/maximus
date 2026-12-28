"""A speech model that hears a whole utterance at once, after its end, over ``POST /v1/audio/transcriptions``.

Both llama.cpp's server and NeMo-Speech.cpp have that address. They differ in the fields next to the sound.
Each serves one model, so nobody names it: NeMo-Speech.cpp answers 404 to a name that it does not know.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import wave
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from . import RecogniserError
from .beside import Beside, Door
from .wire import SAMPLE_RATE

log = logging.getLogger("maximus.recogniser")

#: Of an answer, in bytes. A minute of fast speech has about 1500 characters.
LARGEST = 16_384
LONGEST_S = 30.0  #: Whoever asks mostly gives up much sooner.
#: How many sentences in a row may come too late before its program is started anew. It may just be slow.
MOST_LATE = 5


@dataclass(frozen=True)
class How:
    """What one kind of server wants to know."""

    fields: Mapping[str, str]
    #: The field for the words that the person may say, and what it holds.
    words: Callable[[Sequence[str]], Mapping[str, str]]


#: llama.cpp. Without the language, some models translate or guess. A model that takes no words ignores them.
LLAMA = How(
    {"response_format": "json", "language": "en", "temperature": "0"},
    lambda words: {"prompt": ", ".join(words)},
)
#: NeMo-Speech.cpp. Its words changed nothing for Nemotron in our measurements.
NEMO = How(
    {"response_format": "json"},
    lambda words: {"speech_contexts": json.dumps([{"phrases": list(words), "boost": 2.5}])},
)


class Again:
    """``base_url`` ends in ``/v1``. With ``beside``, that has the address: the server started the program."""

    def __init__(
        self,
        model: str,
        base_url: str,
        how: How,
        *,
        key: str | None = None,
        beside: Beside | None = None,
        may_restart: bool = True,
    ) -> None:
        """``may_restart`` is false if somebody else needs the same program."""
        self.name = model
        self._url, self._how, self._key = base_url, how, key
        self._beside, self._may_restart, self._late = beside, may_restart, 0
        self._door: Door | None = None  # that was asked last
        # Each question has a connection of its own, so that it is looked at before the sound goes there.
        limits = httpx.Limits(max_keepalive_connections=0)
        self._client = httpx.AsyncClient(trust_env=False, timeout=LONGEST_S, limits=limits)

    async def hear(self, sound: bytes, expected: Sequence[str] = ()) -> str:
        """The text of this mono 16-bit PCM. Whoever waits decides for how long.

        Raises :class:`~maximus_server.recognisers.RecogniserError`, never with a word of what was said.
        """
        door = self._door = await self._beside.ready() if self._beside else None
        url, key = (door.url, door.key) if door else (self._url, self._key)
        words = self._how.words(expected) if expected else {}
        request = self._client.build_request(
            "POST",
            f"{url.rstrip('/')}/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            data={**self._how.fields, **words},
            files={"file": ("speech.wav", await asyncio.to_thread(_wav, sound), "audio/wav")},
            extensions={"trace": self._look_at(door)},
        )
        try:
            answer = await self._client.send(request, stream=True)
            try:
                text = _text(answer.status_code, await _body(answer))
            finally:
                await answer.aclose()
        except httpx.HTTPError as error:
            raise RecogniserError(f"cannot reach the second recogniser: {type(error).__name__}") from None
        self._late = 0
        return text

    async def ready(self) -> None:
        """Waits while its program starts."""
        if self._beside is not None:
            await self._beside.ready()

    def close(self) -> None:
        """Ends its program, if that is its own. Otherwise it ends with the server."""
        if self._beside is not None and self._may_restart:
            self._beside.close()

    def was_late(self) -> None:
        """Nobody waited for its answer any longer. If that happens again and again, it is started anew."""
        self._late += 1
        if self._late < MOST_LATE:
            return
        self._late = 0
        log.warning("the second recogniser was too late %d times in a row", MOST_LATE)
        if self._beside is not None and self._may_restart:
            self._beside.give_up(self._door)

    def _look_at(self, door: Door | None) -> Callable[[str, Mapping[str, Any]], Any]:
        """Looks at a new connection before the key and the sound go there: see ``peer.py``."""

        async def look(event: str, about: Mapping[str, Any]) -> None:
            if event != "connection.connect_tcp.complete" or self._beside is None or door is None:
                return
            ours = about["return_value"].get_extra_info("client_addr")[1]
            if not await asyncio.to_thread(self._beside.holds, door, ours):
                raise RecogniserError("another program answers in the place of the second recogniser")

        return look


def _wav(sound: bytes) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(sound)
    return file.getvalue()


async def _body(answer: httpx.Response) -> bytes:
    body = b""
    async for some in answer.aiter_bytes():
        body += some
        if len(body) > LARGEST:
            raise RecogniserError("the second recogniser sent far too much")
    return body


def _text(status: int, body: bytes) -> str:
    if status != httpx.codes.OK:
        raise RecogniserError(f"the second recogniser refused, with status {status}")
    try:
        answer = json.loads(body)
    except ValueError:
        answer = None
    text = answer.get("text") if isinstance(answer, dict) else None
    if not isinstance(text, str):
        raise RecogniserError("the second recogniser sent something that is no text")
    return " ".join(text.split())
