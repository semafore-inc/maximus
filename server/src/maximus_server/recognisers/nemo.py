"""A streaming speech model served by NeMo-Speech.cpp, such as Nemotron, over its own WebSocket protocol.

The messages are those of version 0.4.0. After a pause it finishes a part of the text by itself and goes on
with the next part, so only ``committed`` says that this was all.
"""

from __future__ import annotations

import math
from collections.abc import AsyncGenerator, AsyncIterable, Iterator, Mapping, Sequence
from contextlib import aclosing
from difflib import SequenceMatcher
from itertools import groupby
from typing import Any

from websockets.asyncio.client import ClientConnection

from . import Spoken
from .beside import Beside
from .loudness import Loudness
from .wire import SAMPLE_RATE, Realtime, Writing, tell, text_of, too_soon

#: How far a word began before the place in the sound that comes with it. NeMo-Speech.cpp writes a word down
#: as it ends. Measured with Nemotron at 160 ms and made-up voices, for words after a pause: median 0.51 s.
#: Only for a word of which the sound itself says nothing.
BEHIND_S = 0.45
#: How long after its end a word is written down: the same measurement, less the length of a short word.
LATE_S = 0.2
LONGEST_S = 1.5  #: No word is longer than this,
SHORTEST_S = 0.06  #: and none is shorter.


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


def _begins(ends: Sequence[float], sound: Loudness) -> Iterator[float]:
    """When each word began, from where it was written down, and the one before it.

    The program tells no time of a word, only how much sound it has used for a piece of the text. Words of one
    piece share the time from where the first of them began.
    """
    before: float | None = None
    for place, same in groupby(ends):
        count, begin = len(list(same)), _began(before, place, sound)
        length = max(0.0, place - LATE_S - begin) / count
        yield from (begin + n * length for n in range(count))
        before = place


def _began(before: float | None, place: float, sound: Loudness) -> float:
    """When the first word began that was written down at ``place``. ``before``: the place of the last one."""
    earliest = max(0.0, place - LONGEST_S, before - LATE_S if before is not None else 0.0)
    onset = sound.onset(earliest, place - SHORTEST_S)
    if onset is not None:
        return onset
    if before is not None and sound.is_loud(earliest):
        return earliest  # without a pause, a word begins where the one before it ended
    return max(earliest, place - BEHIND_S)


def _placed(said: str | Spoken, sound: Loudness) -> str | Spoken:
    """The same text, with each word where its sound began."""
    if isinstance(said, str):
        return said
    begins = _begins([end for _, _, end in said.words], sound)
    words = tuple((word, begin, end) for (word, _, end), begin in zip(said.words, begins, strict=True))
    return Spoken(said.text, words)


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
    """The text only grows until the part is finished, and only then numbers are written as digits.

    That is so for the models that write as they listen, such as Nemotron: ``CacheStreamRunner`` in the source
    of 0.4.0. If text did change, the whole part would come again, and nothing would say so. For them, that
    happens only where a mark for the language is taken out, together with the space before it.
    """
    known = part.rstrip()
    return added if known and known != part and added.startswith(known) else part + added


class NemoRecogniser(Realtime):
    """See :class:`~maximus_server.recognisers.Recogniser`. ``base_url`` ends in ``/v1``.

    The program serves one speech model, so ``model`` is only for the log.
    """

    path = "/audio/transcriptions/realtime"

    def __init__(
        self, model: str, base_url: str, *, key: str | None = None, beside: Beside | None = None
    ) -> None:
        super().__init__(f"nemo:{model}", base_url, key=key, beside=beside)

    def _writing(self) -> Writing:
        return _Written()

    async def _hear(self, sound: AsyncIterable[bytes]) -> AsyncGenerator[str | Spoken, None]:
        loudness = Loudness()
        async with aclosing(super()._hear(loudness.listen(sound))) as texts:
            async for said in texts:
                yield _placed(said, loudness)

    async def _begin(self, connection: ClientConnection) -> None:
        # Nobody tells Maximus the language, so the model has to find out.
        wanted = {"sample_rate": SAMPLE_RATE, "language": "auto", "automatic_punctuation": True}
        await tell(connection, "session.update", session=wanted)

    async def _piece(self, connection: ClientConnection, piece: bytes) -> None:
        await connection.send(piece)

    async def _end(self, connection: ClientConnection) -> None:
        await tell(connection, "input_audio_buffer.commit")
