"""Whether two words are the same, perhaps spelled differently, in a time that does not grow with the text.

Recognisers change the spelling of words while they listen. Each new version of a sentence is compared with
the one before it, on the event loop that everybody shares. So a word is first looked up as it is written, its
spelling is compared only with the words near its place, and only so many times.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from difflib import SequenceMatcher
from itertools import starmap

#: How many words before and after its place a word is looked for.
NEAR = 12
#: How many pairs of letters are compared in one text at most. Nobody's words change more than this at once.
MOST = 100_000
_ONE_WORD = 100  # what every comparison costs, however short the words are
#: No word that people say is longer. A longer one must be written the same.
LONGEST = 40


def looks_alike(word: str, other: str) -> bool:
    """Whether most letters are the same, in the same order. Numbers must be equal."""
    if word == other:
        return True
    if word.isdigit() or other.isdigit() or max(len(word), len(other)) > LONGEST:
        return False
    if 2 * min(len(word), len(other)) < 0.7 * (len(word) + len(other)):
        return False  # not even if every letter were there
    return SequenceMatcher(None, word, other).ratio() >= 0.7


def cost(word: str, other: str) -> int:
    """How much of ``MOST`` this comparison takes."""
    return _ONE_WORD + min(len(word), LONGEST) * min(len(other), LONGEST)


def missing(
    words: Sequence[str], others: Sequence[str], alike: Callable[[str, str], bool] = looks_alike
) -> tuple[tuple[int, ...], bool]:
    """The places in ``words`` of those that ``others`` lack, and whether there were too many to compare.

    Those that were not compared any more are not among them.
    """
    written = frozenset(others)
    shift = len(others) - len(words)
    left = MOST
    found: list[int] = []
    for at, word in enumerate(words):
        if word in written:
            continue
        near = {n for middle in (at, at + shift) for n in range(middle - NEAR, middle + NEAR + 1)}
        close = [others[n] for n in sorted(near) if 0 <= n < len(others)]
        left -= sum(cost(word, other) for other in close)
        if left < 0:
            return tuple(found), True
        if not any(alike(word, other) for other in close):
            found.append(at)
    return tuple(found), False


def all_alike(words: Sequence[str], others: Sequence[str], alike: Callable[[str, str], bool]) -> bool:
    """Whether each word is like the one at its place. ``False`` if there are too many to compare."""
    changed = [(word, other) for word, other in zip(words, others, strict=False) if word != other]
    return sum(starmap(cost, changed)) <= MOST and all(starmap(alike, changed))
