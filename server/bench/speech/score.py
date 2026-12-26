"""Compares what was heard with what was said, by counting. No model judges another here."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

#: Two ways to say the same. Both sides are changed, so neither way costs anything.
_SAME = {
    "don't": "do not", "dont": "do not", "won't": "will not", "i'll": "i will", "it's": "it is",
    "that's": "that is", "isn't": "is not", "can't": "can not", "cannot": "can not", "ok": "okay",
    "barchart": "bar chart",
}  # fmt: skip


#: "l' envoie" is "l'envoie".
_SHORT = re.compile(r"\b([cdjlmnst]|qu)'\s+")


def words(text: str) -> tuple[str, ...]:
    """The words in lower case, without punctuation. Accents and vowel signs stay."""
    text = unicodedata.normalize("NFKC", text).lower().replace("’", "'")
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")  # such as a joiner within a Hindi word
    text = _SHORT.sub(r"\1'", text)
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" or c == "'" else " " for c in text)
    found = [w.strip("'") for w in kept.split()]
    return tuple(part for w in found if w for part in _SAME.get(w, w).split())


@dataclass(frozen=True)
class Match:
    """How what was heard fits to what was said."""

    wrong: int  #: Words put in the place of others, left out or added.
    said: int
    #: For each word that was said, where the same word is in what was heard.
    where: tuple[int | None, ...]


def compare(said: Sequence[str], heard: Sequence[str], *, so_far: bool = False) -> Match:
    """The smallest number of changes that turn one into the other.

    ``so_far``: what was heard is only the beginning, so it is compared with the beginning that fits it best,
    and with the longest of those that fit equally well, because words are left out more often than added.
    """
    rows = [list(range(len(heard) + 1))]
    for n, one in enumerate(said, 1):
        row = [n]
        for k, two in enumerate(heard, 1):
            row.append(min(rows[-1][k - 1] + (one != two), rows[-1][k] + 1, row[-1] + 1))
        rows.append(row)
    where: list[int | None] = [None] * len(said)
    until = min(range(len(rows)), key=lambda n: (rows[n][-1], -n)) if so_far else len(said)
    n, k = until, len(heard)
    while n and k:
        same = said[n - 1] == heard[k - 1]
        if rows[n][k] == rows[n - 1][k - 1] + (not same):
            if same:
                where[n - 1] = k - 1
            n, k = n - 1, k - 1
        elif rows[n][k] == rows[n - 1][k] + 1:
            n -= 1
        else:
            k -= 1
    return Match(rows[until][-1], until, tuple(where))


def places(keys: Sequence[str], said: Sequence[str]) -> list[range]:
    """Where the words that turn the meaning round were said. "Don't" is one of them, not two."""
    found: list[range] = []
    for key in sorted((words(k) for k in keys), key=len, reverse=True):
        for start in range(len(said) - len(key) + 1):
            place = range(start, start + len(key))
            if tuple(said[start : start + len(key)]) == key and not any(set(place) & set(p) for p in found):
                found.append(place)
    return found


def lost(keys: Sequence[str], said: Sequence[str], match: Match) -> int:
    """How many of them were not heard in their place, or only in part."""
    return sum(any(match.where[n] is None for n in place) for place in places(keys, said))
