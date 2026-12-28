"""When the words of a corrected text were said, by the times of the words that they replace."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from ..rules import plain
from . import Spoken
from .alike import where

_Word = tuple[str, float, float]


def with_times(text: str, before: Spoken) -> Spoken:
    """``text`` with times. Words that nobody had heard before share the time of those in their place."""
    if not before.words:
        return Spoken(text)
    words = text.split()
    places = where([plain(word) for word in words], [plain(word) for word, _, _ in before.words])
    return Spoken(text, tuple(_timed(words, places, before.words)))


def _timed(words: Sequence[str], places: Sequence[int | None], old: Sequence[_Word]) -> Iterator[_Word]:
    new: list[str] = []  # that have no place of their own
    after = 0  # the first old word that is not used yet
    for word, place in zip((*words, ""), (*places, len(old)), strict=True):
        if place is None:
            new.append(word)
            continue
        yield from _shared(new, old, after, place)
        new = []
        if place < len(old):
            yield (word, *old[place][1:])
            after = place + 1


def _shared(new: Sequence[str], old: Sequence[_Word], start: int, end: int) -> Iterator[_Word]:
    """The new words in the time of the old ones from ``start`` to ``end``, or between two of them."""
    if not new:
        return
    if start < end:
        begin, until = old[start][1], old[end - 1][2]
    else:
        begin = until = old[start - 1][2] if start else old[0][1]
    length = max(0.0, until - begin) / len(new)
    yield from ((word, begin + n * length, begin + (n + 1) * length) for n, word in enumerate(new))
