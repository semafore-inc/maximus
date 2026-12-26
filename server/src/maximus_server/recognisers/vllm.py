"""A streaming speech model served by vLLM, over its ``/v1/realtime`` WebSocket.

The messages are those of vLLM 0.35.0. vLLM writes text only at the end of what it wrote before.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any

from websockets.asyncio.client import ClientConnection

from . import RecogniserError
from .beside import Beside
from .wire import Realtime, Writing, tell, text_of, too_soon


class _Written(Writing):
    def take(self, event: Mapping[str, Any], *, all_sent: bool) -> bool:
        match event.get("type"):
            case "transcription.delta":
                added = text_of(event, "delta")
                self.text += added
                return bool(added)
            case "transcription.done":
                whole = text_of(event, "text")
                if not all_sent:
                    raise too_soon()
                if whole.strip() != self.text.strip():  # a "but do not" may be missing
                    raise RecogniserError("the last text is not the one that was written")
                self.over = True
                return True
        return False


class VllmRecogniser(Realtime):
    """See :class:`~maximus_server.recognisers.Recogniser`. ``base_url`` ends in ``/v1``."""

    path = "/realtime"

    def __init__(
        self, model: str, base_url: str, *, key: str | None = None, beside: Beside | None = None
    ) -> None:
        super().__init__(f"vllm:{model}", base_url, key=key, beside=beside)
        self._model = model

    def _writing(self) -> Writing:
        return _Written()

    async def _begin(self, connection: ClientConnection) -> None:
        await tell(connection, "session.update", model=self._model)
        await tell(connection, "input_audio_buffer.commit")  # starts writing, before there is any sound

    async def _piece(self, connection: ClientConnection, piece: bytes) -> None:
        await tell(connection, "input_audio_buffer.append", audio=base64.b64encode(piece).decode("ascii"))

    async def _end(self, connection: ClientConnection) -> None:
        await tell(connection, "input_audio_buffer.commit", final=True)
