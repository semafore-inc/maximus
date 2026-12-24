"""Clients for streaming recognisers. Each speaks the protocol of one server program."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Protocol

from .wire import Closed, Socket, connect


class HearingError(RuntimeError):
    """The recogniser could not go on. The text never repeats what was heard."""


@dataclass(frozen=True)
class Heard:
    """All that was heard of one utterance until now."""

    text: str
    final: bool


class Recogniser(Protocol):
    """Anything that turns sound into words while it arrives."""

    name: str

    def hear(self, packets: AsyncIterator[bytes], lang: str) -> AsyncGenerator[Heard, None]:
        """Takes sound until ``packets`` ends, and gives the text whenever there is more of it."""
        ...


class _Realtime:
    """What both protocols share: one connection for each utterance, sound going out while text comes in."""

    path = ""

    def __init__(self, name: str, url: str, *, key: str | None = None, patience: float = 10.0) -> None:
        """``url`` starts with ``ws://`` and has no path. ``patience`` is how long the final text may take."""
        self.name = name
        self._url = url.rstrip("/") + self.path
        self._key = key
        self._patience = patience

    async def hear(self, packets: AsyncIterator[bytes], lang: str) -> AsyncGenerator[Heard, None]:
        """See :class:`Recogniser`."""
        try:
            socket = await connect(self._url, key=self._key)
        except Closed as error:
            raise HearingError(str(error)) from None
        sending: asyncio.Task[None] | None = None
        try:
            await self._begin(socket, lang)
            sending = asyncio.create_task(self._send_all(socket, packets))
            text = ""
            while True:
                message = await self._next(socket, sending)
                more, final = self._read(message)
                if final is not None:
                    yield Heard(final, True)
                    return
                if more:
                    text += more
                    yield Heard(text, False)
        except Closed as error:
            raise HearingError(str(error)) from None
        finally:
            if sending is not None:
                sending.cancel()
                with suppress(asyncio.CancelledError, Closed):
                    await sending
            await socket.close()

    async def _next(self, socket: Socket, sending: asyncio.Task[None]) -> dict[str, Any]:
        """The next message. Once all sound is sent, it has to come soon."""
        waiting = asyncio.ensure_future(socket.receive())
        try:
            if not sending.done():
                await asyncio.wait({waiting, sending}, return_when=asyncio.FIRST_COMPLETED)
            if sending.done():
                sending.result()  # raises what went wrong there
                async with asyncio.timeout(self._patience):
                    raw = await waiting
            else:
                raw = await waiting
        except TimeoutError:
            raise HearingError("the final text did not come") from None
        finally:
            waiting.cancel()
        try:
            message = json.loads(raw)
        except ValueError:
            raise HearingError("something unreadable came") from None
        if not isinstance(message, dict):
            raise HearingError("something unreadable came")
        if message.get("type") == "error":
            found = message.get("error")
            code = found.get("code") if isinstance(found, dict) else message.get("code")
            raise HearingError(f"the recogniser reported an error: {str(code)[:60]}")
        return message

    async def _send_all(self, socket: Socket, packets: AsyncIterator[bytes]) -> None:
        async for packet in packets:
            await self._send(socket, packet)
        await self._end(socket)

    async def _begin(self, socket: Socket, lang: str) -> None:
        raise NotImplementedError

    async def _send(self, socket: Socket, packet: bytes) -> None:
        raise NotImplementedError

    async def _end(self, socket: Socket) -> None:
        raise NotImplementedError

    def _read(self, message: dict[str, Any]) -> tuple[str, str | None]:
        """More text, and the whole text when it is final."""
        raise NotImplementedError


class VllmRealtime(_Realtime):
    """vLLM's ``/v1/realtime``, as in 0.35.0 (``vllm/entrypoints/speech_to_text/realtime``)."""

    path = "/v1/realtime"

    async def _begin(self, socket: Socket, lang: str) -> None:
        await socket.send_json(type="session.update", model=self.name)
        await socket.send_json(type="input_audio_buffer.commit")  # here this means "start"

    async def _send(self, socket: Socket, packet: bytes) -> None:
        await socket.send_json(type="input_audio_buffer.append", audio=base64.b64encode(packet).decode())

    async def _end(self, socket: Socket) -> None:
        await socket.send_json(type="input_audio_buffer.commit", final=True)

    def _read(self, message: dict[str, Any]) -> tuple[str, str | None]:
        if message.get("type") == "transcription.done":
            return "", str(message.get("text") or "")
        return (str(message.get("delta") or "") if message.get("type") == "transcription.delta" else ""), None


#: What the server takes for a language. One that it does not know silently becomes "find out yourself".
NEMO_LANGUAGES = {"en": "en-US", "es": "es-US", "fr": "fr-FR", "hi": "hi-IN", "it": "it-IT", "pt-BR": "pt-BR"}


class NemoRealtime(_Realtime):
    """NeMo-Speech.cpp's ``/v1/audio/transcriptions/realtime``, as in 0.4.0 (``docs/api.md`` there)."""

    path = "/v1/audio/transcriptions/realtime"
    _ABOUT = "conversation.item.input_audio_transcription."

    async def _begin(self, socket: Socket, lang: str) -> None:
        await socket.send_json(
            type="session.update",
            session={
                "sample_rate": 16000,
                "language": NEMO_LANGUAGES.get(lang, lang),
                "automatic_punctuation": True,
            },
        )

    async def _send(self, socket: Socket, packet: bytes) -> None:
        await socket.send(packet)

    async def _end(self, socket: Socket) -> None:
        await socket.send_json(type="input_audio_buffer.commit")

    def _read(self, message: dict[str, Any]) -> tuple[str, str | None]:
        kind = message.get("type")
        if kind == f"{self._ABOUT}completed":
            return "", str(message.get("transcript") or "")
        return (str(message.get("delta") or "") if kind == f"{self._ABOUT}delta" else ""), None


PROTOCOLS: dict[str, type[_Realtime]] = {"vllm-realtime": VllmRealtime, "nemo-realtime": NemoRealtime}
