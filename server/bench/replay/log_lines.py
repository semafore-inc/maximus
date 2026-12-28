"""Reads the lines of a server log, one event for each line that says something about a request.

Only what a line says is kept. Lines that nobody here knows are left out.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TypeVar

_STAMP = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)[,.](\d{3}) [A-Z]+ (maximus\S*|semafore): (.*)")
_BARE = re.compile(r"[A-Z]+ maximus\.\S+: ")


class NoTimes(ValueError):
    """A log whose lines have no time. Nothing can be said about it."""


@dataclass(frozen=True)
class Event:
    """Something at a moment, in seconds."""

    at: float


@dataclass(frozen=True)
class Started(Event):
    """The server started."""


@dataclass(frozen=True)
class Runs(Event):
    """Which revisions and models run."""

    what: str


@dataclass(frozen=True)
class Heard(Event):
    """The words that a question is asked with."""

    words: str


@dataclass(frozen=True)
class Asked(Event):
    """A question to the model, and what had held it, in seconds."""

    held: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class Wrote(Event):
    """One line of the model."""

    line: str


@dataclass(frozen=True)
class Answered(Event):
    """What an answer was."""

    kind: str
    ms: float
    why: str
    screen: str
    person: str
    dropped: tuple[str, ...] = ()
    shapes: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()


@dataclass(frozen=True)
class Said(Event):
    """What the device said about a step, in the words of an earlier line than :class:`Stepped`."""

    kind: str
    role: str


@dataclass(frozen=True)
class Stepped(Event):
    """How a step ended."""

    id: str
    kind: str
    status: str
    reason: str
    ms: float
    asked: str | None  #: ``yes`` or ``no``, if the person was asked.
    about: str

    @property
    def sent(self) -> float:
        """When it went to the device."""
        return self.at - self.ms / 1000


@dataclass(frozen=True)
class Checked(Event):
    """Whether a step had worked, as the server found out."""

    id: str
    answer: str
    after_ms: float


@dataclass(frozen=True)
class Paid(Event):
    """An answer of a hosted model. Checks and looks are among them."""

    ms: float
    usd: float | None
    thinking: bool

    @property
    def asked(self) -> float:
        """When the question was sent."""
        return self.at - self.ms / 1000


@dataclass(frozen=True)
class Reviewed(Event):
    """A thinking model has looked at how a request goes."""

    judged: str
    ms: float


@dataclass(frozen=True)
class Noted(Event):
    """The server gave up a way, or a request, and says why."""

    what: str


@dataclass(frozen=True)
class Ended(Event):
    """A request ended."""

    how: str


Read = Callable[[float, re.Match[str]], Event]
E = TypeVar("E", bound=Event)


def _text(found: str) -> str:
    try:
        value = ast.literal_eval(found)
    except (SyntaxError, ValueError):
        return found
    return value if isinstance(value, str) else found


def _asked(at: float, m: re.Match[str]) -> Asked:
    held = re.findall(r"(\w+) (\d+) ms", m[1])
    return Asked(at, tuple((name, int(ms) / 1000) for name, ms in held))


def _split(found: str | None, sign: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in found.split(sign)) if found else ()


def _answered(at: float, m: re.Match[str]) -> Answered:
    return Answered(
        at, m["kind"], float(m["ms"]), m["why"], m["screen"], m["person"],
        _split(m["dropped"], ","), _split(m["shapes"], ";"), _split(m["kept"], ","),
    )  # fmt: skip


def _stepped(at: float, m: re.Match[str]) -> Stepped:
    return Stepped(
        at, m["id"], m["kind"], m["status"], m["reason"] or "", float(m["ms"]), m["asked"], m["about"] or ""
    )


def _paid(at: float, m: re.Match[str]) -> Paid:
    return Paid(at, float(m[1]), None if m[2] == "unknown" else float(m[2]), "with thinking" in m[0])


_LINES: tuple[tuple[str, re.Pattern[str], Read], ...] = (
    ("semafore", re.compile(r"maximus listening on"), lambda at, m: Started(at)),
    ("maximus.revisions", re.compile(r"revisions: (.*)"), lambda at, m: Runs(at, m[1])),
    ("maximus.text", re.compile(r"heard: (.*)"), lambda at, m: Heard(at, _text(m[1]))),
    ("maximus.text", re.compile(r"wrote: (.*)"), lambda at, m: Wrote(at, _text(m[1]))),
    ("maximus.speed.question", re.compile(r"a question: .*held by: (.*)"), _asked),
    (
        "maximus.answers",
        re.compile(
            r"an answer \((?P<kind>[^)]*)\) after (?P<ms>-?\d+) ms, (?P<why>[^,]*), (?P<screen>[^,]*), "
            r"the person (?P<person>spoke|was quiet)"
            r"(?:, dropped: (?P<dropped>[\w, ]+?)(?: \[(?P<shapes>[^\]]*)\])?)?"
            r"(?:, kept back: (?P<kept>.*))?$"
        ),
        _answered,
    ),
    (
        "maximus.steps",
        re.compile(
            r"step (?P<id>\w+): (?P<kind>\w+), (?P<status>\w+)(?: \((?P<reason>[^)]*)\))?, "
            r"(?P<ms>-?\d+) ms, sent -?\d+ ms after the last word"
            r"(?:, asked: (?P<asked>yes|no) \((?P<about>[^)]*)\))?"
        ),
        _stepped,
    ),
    (
        "maximus.steps",
        re.compile(r"(\w+) \| ([^|]*?) ?\| \w+ \| .* \| .*"),
        lambda at, m: Said(at, m[1], m[2].strip()),
    ),
    (
        "maximus.steps",
        re.compile(r"check of (\w+): (\w+), (-?\d+) ms after it ended"),
        lambda at, m: Checked(at, m[1], m[2], float(m[3])),
    ),
    (
        "maximus.steps",
        re.compile(r"(?:the model|the person|a request) (looks afresh|is asked|failed) \((\w+)\)"),
        lambda at, m: Noted(at, f"{m[1]} ({m[2]})"),
    ),
    (
        "maximus.answers",
        re.compile(r"a review \((\w+)\) [^,]*, after (-?\d+) ms"),
        lambda at, m: Reviewed(at, m[1], float(m[2])),
    ),
    (
        "maximus.review",
        re.compile(r"a review: (\w+) after (-?\d+) ms"),
        lambda at, m: Reviewed(at, m[1], float(m[2])),
    ),
    ("maximus.hosted", re.compile(r"an answer of .*whole (\d+) ms, cost (unknown|[\d.]+).*"), _paid),
    ("maximus", re.compile(r"a request \(([^)]*)\)"), lambda at, m: Ended(at, m[1])),
)


def _event(at: float, logger: str, text: str) -> Event | None:
    for name, pattern, make in _LINES:
        fits = logger == name or (name == "maximus" and logger.startswith("maximus."))
        if fits and (match := pattern.match(text)):
            return make(at, match)
    return None


@dataclass(frozen=True)
class _Window:
    """From when to when, as ``HH:MM:SS`` or with a date in front."""

    since: str = ""
    until: str = ""

    def has(self, stamp: str) -> bool:
        """Whether a line from that second counts."""
        return (not self.since or _cut(stamp, self.since) >= self.since) and (
            not self.until or _cut(stamp, self.until) <= self.until
        )


def _cut(stamp: str, like: str) -> str:
    """The part of a line's time that can be compared."""
    return stamp if "-" in like else stamp[11:]


def read(lines: Iterable[str], since: str = "", until: str = "") -> tuple[Event, ...]:
    """Every event between two moments. Raises :class:`NoTimes` if there are lines but none has a time."""
    window, found, bare, timed = _Window(since, until), [], False, False
    for line in lines:
        match = _STAMP.match(line.rstrip("\n"))
        if match is None:
            bare = bare or _BARE.match(line) is not None
            continue
        timed = True
        if not window.has(match[1]):
            continue
        at = datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S").timestamp() + int(match[2]) / 1000
        event = _event(at, match[3], match[4])
        if event is not None:
            found.append(event)
    if bare and not timed:
        raise NoTimes("the lines of this log have no time in front")
    return tuple(found)


def of_kind(events: Iterable[Event], kind: type[E]) -> tuple[E, ...]:
    """The events of one kind."""
    return tuple(one for one in events if isinstance(one, kind))
