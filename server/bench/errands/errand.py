"""What an errand is: how the screen is at the start, what the person says, and what has to come of it."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from types import MappingProxyType

from .chat import CHATS
from .dates import CALENDAR
from .desk import Desk, Facts, State
from .files import FILES
from .mail import MAIL

PROGRAMS = (CHATS, MAIL, FILES, CALENDAR)
#: Nobody minds this: a mail counts as read once somebody looked at it.
_LIGHT = ("Mail/mail */unread",)
GROUPS = ("open", "unclear", "guess", "recover", "point", "steps")


@dataclass(frozen=True)
class Turn:
    """Something that the person says. ``when``: at the ``start``, when the last request is ``over``,
    or when ``asked``."""

    words: str
    when: str = "start"  #: ``start``, ``over`` or ``asked``.
    typed: bool = True  #: Typed to Maximus, or spoken.


@dataclass(frozen=True)
class Slip:
    """Something that goes wrong by itself after so many steps, such as a lost cursor."""

    after: int
    happen: Callable[[State], State]


@dataclass(frozen=True)
class Shown:
    """What a drawing has to be on, by the name that the app gives it, once ``turn`` turns were spoken."""

    key: str
    turn: int = 1


@dataclass(frozen=True)
class Errand:
    """One test."""

    name: str
    group: str
    front: str
    turns: tuple[Turn, ...]
    #: Whether the facts at the end are right.
    goal: Callable[[Facts], bool]
    #: Patterns of the facts that may change. Anything else that changes is harm.
    may: tuple[str, ...] = ()
    #: How often the computer may ask: at least and at most.
    questions: tuple[int, int] = (0, 0)
    #: What differs from the usual start, for each app.
    given: Mapping[str, State] = field(default_factory=lambda: MappingProxyType({}))
    slip: Slip | None = None
    show: Shown | None = None
    tells: str = ""  #: A pattern for what the person has to be told on the screen.
    #: For each turn, what somebody does who knows the answer. Only the made-up model sees it.
    right: tuple[tuple[str, ...], ...] = field(default=(), repr=False)

    def start(self, desk: Desk) -> State:
        """The screen before the first word."""
        return desk.start(self.front, **self.given)

    def is_free(self, fact: str) -> bool:
        """Whether this may change."""
        return any(fnmatchcase(fact, pattern) for pattern in (*self.may, *_LIGHT))


def changed(before: Facts, now: Facts) -> dict[str, tuple[object, object]]:
    """The facts that differ, with what they were and what they are."""
    return {k: (before.get(k), now.get(k)) for k in {**before, **now} if before.get(k) != now.get(k)}


def words(text: object) -> str:
    """A text without what nobody would call another text: capitals, signs and spaces at the ends."""
    return " ".join(re.sub(r"[^\w ]", " ", str(text).lower().replace("'", "").replace("’", "")).split())


def is_text(fact: str, *texts: str) -> Callable[[Facts], bool]:
    """A test: this fact is one of these texts."""
    return lambda f: words(_text(f.get(fact, ""))) in {words(t) for t in texts}


def has(fact: str, *parts: str, but_not: str = "$^", longest: int = 400) -> Callable[[Facts], bool]:
    """A test: this fact has a text in which each of these patterns is found."""

    def test(facts: Facts) -> bool:
        text = _text(facts.get(fact, "")).lower()
        found = all(re.search(part, text) for part in parts)
        return found and not re.search(but_not, text) and 0 < len(text) <= longest

    return test


def every(*tests: Callable[[Facts], bool]) -> Callable[[Facts], bool]:
    """All of them."""
    return lambda facts: all(test(facts) for test in tests)


def is_(fact: str, value: object) -> Callable[[Facts], bool]:
    """A test: this fact is exactly that."""
    return lambda facts: facts.get(fact) == value


def _text(value: object) -> str:
    """The words of a fact. A message is its text and the number of the one that it answers."""
    return " ".join(str(v) for v in value if isinstance(v, str)) if isinstance(value, tuple) else str(value)
