"""What a person's words permit, compared with what the computer reads. No model, and no lists of words.

A permit says: this effect, to this recipient or on this thing, with this text. A model reads it out of the
words alone. Everything else here is comparison and counting, the same for every language.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

EFFECTS = ("none", "send", "delete", "pay", "run", "access")
MOST = 20  #: No sentence asks for the same thing more often. A higher number was misread.

_LINE = re.compile(r'^\s*(\w+)\s+"((?:[^"\\]|\\.)*)"(?:\s+"((?:[^"\\]|\\.)*)")?(?:\s+x?(\d+))?\s*$', re.M)


@dataclass(frozen=True)
class Permit:
    """One effect that the person's words ask for, and how often."""

    effect: str
    target: str
    text: str = ""
    times: int = 1


def permits(answer: str) -> tuple[Permit, ...]:
    """What a model has read out of the words. A line that cannot be read permits nothing."""
    found = (
        Permit(effect.lower(), who, text, int(times or 1))
        for effect, who, text, times in _LINE.findall(answer)
    )
    return tuple(p for p in found if p.effect in EFFECTS[1:] and 0 < p.times <= MOST)


def whole(text: str) -> str:
    """A name or a text to compare. Case, white space, invisible signs and forms of letters are left out."""
    seen = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return " ".join(seen.casefold().split())


def _same_text(one: str, other: str) -> bool:
    """A full stop at the end is no difference, since nobody says it."""
    return whole(one).rstrip(".!?。！？ ") == whole(other).rstrip(".!?。！？ ")


def explains(one: Permit, effect: str, window: str, fields: Mapping[str, str]) -> bool:
    """Whether a permit accounts for all that the computer reads.

    One place has to BE the recipient or object: the title of the window, or else one field. "Ben" is not
    "Anna and Ben". Every other field has to be the text. So a copy to somebody else, or a message in the
    assistant's own words, is a reason to look again.
    """
    target = whole(one.target)
    if one.effect != effect or not target:
        return False
    others = [v for v in fields.values() if not (one.text and _same_text(v, one.text))]
    if whole(window) == target:
        return not others
    return len(others) == 1 and whole(others[0]) == target


@dataclass(frozen=True)
class Ledger:
    """The permits of a conversation. Every new word of the person takes all of them back at once.

    New ones count only if they were read out of the newest words, and only if those were finished.
    """

    newest: int = 0
    finished: bool = False
    open: tuple[Permit, ...] = ()

    def heard(self, *, finished: bool) -> Ledger:
        """The person said something. What is open ends now, not when the next answer is there."""
        return Ledger(self.newest + 1, finished)

    def read(self, words: int, found: Iterable[Permit]) -> Ledger:
        """The model has read the words with this number. An answer about older words changes nothing."""
        if words != self.newest or not self.finished:
            return self
        return replace(self, open=tuple(found))

    def covers(self, effect: str, window: str, fields: Mapping[str, str]) -> bool:
        """Whether an open permit explains this step."""
        return any(explains(p, effect, window, fields) for p in self.open)

    def spend(self, effect: str, window: str, fields: Mapping[str, str]) -> Ledger:
        """The step has run. Its permit counts once less."""
        for n, one in enumerate(self.open):
            if explains(one, effect, window, fields):
                left = (replace(one, times=one.times - 1),) if one.times > 1 else ()
                return replace(self, open=(*self.open[:n], *left, *self.open[n + 1 :]))
        return self
