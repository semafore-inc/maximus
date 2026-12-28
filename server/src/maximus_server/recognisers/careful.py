"""Which of two texts of the same sound counts.

The second one is mostly more exact. But a model that hears a sentence again can also drop a part of it, write
down something else, or lose the "do not". A step that was refused must never run because of that, so then the
first text stays. The reasons never repeat a word.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from difflib import SequenceMatcher
from itertools import pairwise

from ..rules import RISKY_VERBS, limits
from . import RecogniserError
from .alike import tokens, where

#: Ways to say the same "no".
_SAME = {"never": "not", "nope": "no", "nah": "no", "whoa": "wait", "woah": "wait"}
#: Words that turn a request round. If each text has one that the other lacks, neither can be trusted.
_REFUSALS = frozenset(
    ["no", "not", "stop", "wait", "cancel", "without", "except", "unless", "undo", "abort", "halt", "hold",
     "avoid", "nothing", "none", "nobody", "neither", "nor", "leave"]
)  # fmt: skip
_SOME = 4  #: Fewer words than this can all be wrong.
_ALIKE = 0.3  #: The least share of the words that both have in common.
_ECHO = 3  #: So many expected words in a row, in the order of the list, are an echo of it.
_REACH = 4  #: So many words after a refusal say what is refused.
_SOUNDS_LIKE = (
    0.6  #: From here on, two words may be the same sound: "sent" and "send", "the lead" and "delete".
)
_SMALL = frozenset(
    ["a", "an", "and", "at", "do", "for", "from", "in", "is", "it", "me", "my", "of", "on", "or", "our",
     "that", "the", "them", "then", "this", "to", "with", "you"]
)  # fmt: skip


def choose(quick: str, exact: str, expected: Sequence[str] = ()) -> tuple[str, str | None]:
    """The text that counts. If it is the first one, also why.

    Raises :class:`~maximus_server.recognisers.RecogniserError` if the second one refuses something that the
    first one does not, and cannot take its place. Then nobody knows what is not wanted, and the person is
    asked to say it again.
    """
    first, second = _plain(quick), _plain(exact)
    lost = _missing(first, second) or _phrases(quick) - _phrases(exact)
    wrong = _cannot_be(first, second, expected)
    why = wrong or ("it lost a word that stops or limits" if lost else None)
    limited = _missing(second, first)
    # In a text that is wrong as a whole, a "skip" that nobody else heard is as much of a warning as a "no".
    if limited if wrong else lost and limited & _REFUSALS:
        raise RecogniserError("the two texts of the speech do not agree about what is not wanted")
    if why is None and _refuses_another(first, second):
        raise RecogniserError("the two texts of the speech do not agree about which thing is not wanted")
    return (exact, None) if why is None else (quick, why)


def _plain(text: str) -> tuple[str, ...]:
    return tuple(_SAME.get(word, word) for word in tokens(text))


def _missing(said: Sequence[str], heard: Sequence[str]) -> frozenset[str]:
    """The words that stop or limit, and that the other text does not have in their place."""
    places = where(said, heard)
    return frozenset(w for w, place in zip(said, places, strict=True) if place is None and limits(w))


def _phrases(text: str) -> Counter[str]:
    """Those of several words, such as "hands off". Their words mean nothing one by one."""
    return Counter(found for found in limits(text) if " " in found)


def _refuses_another(first: Sequence[str], second: Sequence[str]) -> bool:
    """Whether a "not" that both have belongs to something else in the second text.

    "Send the draft, not the invoice" must not become "send the invoice, not the draft". A thing with a new
    spelling is no reason, only one that has changed its side.
    """
    pairs = [(n, k) for n, k in enumerate(where(first, second)) if k is not None and first[n] in _REFUSALS]
    return any(_moved(first, n, second, k) or _moved(second, k, first, n) for n, k in pairs)


def _moved(one: Sequence[str], n: int, two: Sequence[str], k: int) -> bool:
    """Whether something follows the refusal at ``n`` that is only before the same refusal at ``k``."""
    refused = {word for word in one[n + 1 : n + 1 + _REACH] if word not in _SMALL and not limits(word)}
    return any(word in two[:k] and word not in two[k:] and word not in one[:n] for word in refused)


def _adds_a_risk(first: Sequence[str], second: Sequence[str]) -> bool:
    """Whether it has a "delete" or the like that nothing in the first text sounds like."""
    sounds = [*first, *(a + b for a, b in pairwise(first))]
    return any(
        word in RISKY_VERBS
        and not any(SequenceMatcher(None, word, one).ratio() >= _SOUNDS_LIKE for one in sounds)
        for word in second
    )


def _cannot_be(first: Sequence[str], second: Sequence[str], expected: Sequence[str]) -> str | None:
    """Why the second text cannot be what was said, if so."""
    if not second:
        return "it heard nothing"
    if _echoes(first, second, expected):
        return "it repeats the expected words"
    if _adds_a_risk(first, second):
        return "it adds a step that cannot be undone"
    if len(second) > 2 * len(first) + 3:
        return "it is much longer"
    if len(first) < _SOME:
        return None
    if 2 * len(second) < len(first):
        return "it is much shorter"
    same = sum(place is not None for place in where(first, second))
    return "it is about something else" if same < _ALIKE * len(first) else None


def _echoes(first: Sequence[str], second: Sequence[str], expected: Sequence[str]) -> bool:
    listed = [tokens(one) for one in expected]
    for n in range(len(listed) - _ECHO + 1):
        some = tuple(word for one in listed[n : n + _ECHO] for word in one)
        if _has(second, some) and not _has(first, some):
            return True
    return False


def _has(words: Sequence[str], some: Sequence[str]) -> bool:
    size = len(some)
    return any(tuple(words[n : n + size]) == tuple(some) for n in range(len(words) - size + 1))
