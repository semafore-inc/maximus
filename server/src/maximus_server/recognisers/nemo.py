"""A streaming speech model served by NeMo-Speech.cpp, such as Nemotron, over its own WebSocket protocol.

The messages are those of version 0.4.0. After a pause it finishes a part of the text by itself and goes on
with the next part, so only ``committed`` says that this was all.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from websockets.asyncio.client import ClientConnection

from .wire import SAMPLE_RATE, Realtime, Writing, tell, text_of, too_soon


class _Written(Writing):
    def __init__(self) -> None:
        self._finished, self._part = "", ""

    def take(self, event: Mapping[str, Any], *, all_sent: bool) -> bool:
        before = self.text
        match event.get("type"):
            case "conversation.item.input_audio_transcription.delta":
                self._part = _joined(self._part, text_of(event, "delta"))
            case "conversation.item.input_audio_transcription.completed":
                self._finished = f"{self._finished} {text_of(event, 'transcript').strip()}".strip()
                self._part = ""
            case "input_audio_buffer.committed":
                if not all_sent:
                    raise too_soon()
                self.over = True
        self.text = f"{self._finished} {self._part.strip()}".strip()
        return self.text != before


def _joined(part: str, added: str) -> str:
    """If earlier words change, the whole part comes again, and nothing says so."""
    first = part.split(maxsplit=1)[0].lower() if part.strip() else None
    again = first is not None and added.lower().split(maxsplit=1)[:1] == [first] and not added[0].isspace()
    return added if again else part + added


class NemoRecogniser(Realtime):
    """See :class:`~maximus_server.recognisers.Recogniser`. ``base_url`` ends in ``/v1``.

    The program serves one speech model, so ``model`` is only for the log.
    """

    path = "/audio/transcriptions/realtime"

    def __init__(self, model: str, base_url: str, *, key: str | None = None) -> None:
        super().__init__(f"nemo:{model}", base_url, key=key)

    def _writing(self) -> Writing:
        return _Written()

    async def _begin(self, connection: ClientConnection) -> None:
        # Nobody tells Maximus the language, so the model has to find out.
        wanted = {"sample_rate": SAMPLE_RATE, "language": "auto", "automatic_punctuation": True}
        await tell(connection, "session.update", session=wanted)

    async def _piece(self, connection: ClientConnection, piece: bytes) -> None:
        await connection.send(piece)

    async def _end(self, connection: ClientConnection) -> None:
        await tell(connection, "input_audio_buffer.commit")
