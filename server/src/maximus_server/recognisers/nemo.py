"""A streaming speech model served by NeMo-Speech.cpp, such as Nemotron, over its own WebSocket protocol.

The messages are those of version 0.4.0. After a pause it finishes a part of the text by itself and goes on
with the next part, so only ``committed`` says that this was all.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from difflib import SequenceMatcher
from typing import Any

from websockets.asyncio.client import ClientConnection

from .wire import SAMPLE_RATE, IsOurs, Realtime, Writing, tell, text_of, too_soon

#: How far a word began before the place in the sound that comes with it. NeMo-Speech.cpp writes a word down
#: as it ends. Measured with Nemotron at 160 ms and made-up voices, for words after a pause: median 0.51 s.
BEHIND_S = 0.45


class _Written(Writing):
    def __init__(self) -> None:
        self._finished, self._part = "", ""
        #: Where in the sound each word was written down, in seconds. ``None`` once that is not known of one.
        self._places: tuple[float, ...] | None = ()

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
        self._place(event.get("audio_processed"))
        return self.text != before

    def _place(self, at: Any) -> None:
        """Words that are still there keep their place. New ones at the end belong to the newest sound."""
        if self._places is None:
            return
        words = self.text.split()
        newest = float(at) if isinstance(at, int | float) and math.isfinite(at) else None
        places = tuple(_places([word for word, _, _ in self.words], words, self._places, newest))
        if any(place is None for place in places):
            self._places, self.words = None, ()
            return
        self._places = tuple(place for place in places if place is not None)
        self.words = tuple(
            (word, max(0.0, at - BEHIND_S), at) for word, at in zip(words, self._places, strict=True)
        )


def _places(
    before: Sequence[str], words: Sequence[str], places: Sequence[float], newest: float | None
) -> Iterator[float | None]:
    old, new = [[_bare(word) for word in some] for some in (before, words)]
    if new[: len(old)] == old:  # nearly always
        yield from (*places, *[newest] * (len(new) - len(old)))
        return
    for _, a, b, c, d in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        for n in range(a, a + d - c):  # as many as there are now, in the place of those from a to b
            if n < b:
                yield places[n]
            else:
                yield newest if b == len(old) else places[max(b - 1, 0)]


def _bare(word: str) -> str:
    """Capitals and commas can come later."""
    return "".join(c for c in word.lower() if c.isalnum()) or word


def _joined(part: str, added: str) -> str:
    """If earlier words change, the whole part comes again, and nothing says so."""
    if not part.strip() or not added.strip() or added[0].isspace():
        return part + added
    first, now = (_bare(text.split(maxsplit=1)[0]) for text in (part, added))
    return added if first == now else part + added


class NemoRecogniser(Realtime):
    """See :class:`~maximus_server.recognisers.Recogniser`. ``base_url`` ends in ``/v1``.

    The program serves one speech model, so ``model`` is only for the log.
    """

    path = "/audio/transcriptions/realtime"

    def __init__(
        self, model: str, base_url: str, *, key: str | None = None, is_ours: IsOurs | None = None
    ) -> None:
        super().__init__(f"nemo:{model}", base_url, key=key, is_ours=is_ours)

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
