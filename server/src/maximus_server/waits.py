"""Where the person waited in a request, as numbers: how long, and what each wait went into.

Five waits are kept. From the last word to the first step sent, and to that step done. From the picture that
first shows a step to the next step sent, and the same from the moment that step was done. From the last word
to the end of the request. The benchmark in
``bench/moments`` prints the same numbers from the same code, so that both mean the same thing.

Nothing here holds a word that was said or a picture, so all of it may be written to a log.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

#: What a moment of waiting went into. :meth:`~maximus_server.waiting.Waiting._cause` says which is when.
CAUSES = ("picture", "model", "answer", "sentence", "look", "repeat", "device", "check", "other")
KEEP_MARKS = 4000  #: Of one request. One that watches the screen for hours would grow without end.


@dataclass(frozen=True)
class Timeline:
    """What the request waited for, from each mark until the next one, in seconds on the loop's clock."""

    marks: tuple[tuple[float, str], ...] = ()

    def mark(self, at: float, cause: str) -> Timeline:
        """From now on it waits for ``cause``. The same one again changes nothing."""
        if self.marks and self.marks[-1][1] == cause:
            return self
        return Timeline((*self.marks, (at, cause))[-KEEP_MARKS:])

    def split(self, start: float, end: float) -> dict[str, float]:
        """Milliseconds for each cause between two moments. Before the first mark, nothing is known."""
        found: dict[str, float] = {}
        edges = [(-math.inf, "other"), *self.marks, (math.inf, "")]
        for (since, cause), (until, _) in pairwise(edges):
            part = min(end, until) - max(start, since)
            if part > 0:
                found[cause] = found.get(cause, 0.0) + part * 1000
        return found


@dataclass(frozen=True)
class Wait:
    """One wait in milliseconds, and how much of it went into each cause."""

    ms: float
    causes: Mapping[str, float] = field(default_factory=dict)

    @staticmethod
    def of(numbers: Sequence[Any] | None) -> Wait | None:
        return None if numbers is None else Wait(numbers[0], dict(numbers[1]))

    def numbers(self) -> list[Any]:
        return [round(self.ms, 1), {cause: round(ms, 1) for cause, ms in self.causes.items()}]


@dataclass(frozen=True)
class Waited:
    """The waits of one request. ``None`` is what never happened."""

    ended: str  #: How it ended, as the session's log names it: ``done``, ``failed``, ``given up``.
    steps: int  #: Input steps that were sent.
    first_sent: Wait | None = None  #: From the last word before it until the first step was sent.
    first_done: Wait | None = None  #: The same until the device said that it was done.
    #: For each later step that was written with a picture of the one before it: from the picture that first
    #: showed that one, or from a later word, until it was sent. A step from an older picture has none.
    later: tuple[Wait, ...] = ()
    total: Wait | None = None  #: From the last word until the request ended.
    #: For the same later steps, from the moment the step before was done. That has the wait for its picture.
    after_done: tuple[Wait, ...] = ()

    @staticmethod
    def of(numbers: Mapping[str, Any]) -> Waited:
        """What :meth:`numbers` gave, read from a file."""
        return Waited(
            numbers["ended"],
            numbers["steps"],
            Wait.of(numbers["first_sent"]),
            Wait.of(numbers["first_done"]),
            tuple(Wait(one[0], dict(one[1])) for one in numbers["later"]),
            Wait.of(numbers["total"]),
            tuple(Wait(one[0], dict(one[1])) for one in numbers.get("after_done", ())),
        )

    def numbers(self) -> dict[str, Any]:
        """The same as plain numbers, for a file."""
        return {
            "ended": self.ended,
            "steps": self.steps,
            "first_sent": self.first_sent and self.first_sent.numbers(),
            "first_done": self.first_done and self.first_done.numbers(),
            "later": [one.numbers() for one in self.later],
            "total": self.total and self.total.numbers(),
            "after_done": [one.numbers() for one in self.after_done],
        }


def percentile(values: Iterable[float], share: float) -> float | None:
    """The smallest value that at least ``share`` of the values do not exceed (nearest rank)."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else None


def summed(waits: Iterable[Wait]) -> dict[str, float]:
    """All the milliseconds of each cause."""
    found: dict[str, float] = {}
    for wait in waits:
        for cause, ms in wait.causes.items():
            found[cause] = found.get(cause, 0.0) + ms
    return found


@dataclass(frozen=True)
class Spread:
    """Many waits of one kind: the middle and the slow end, in milliseconds."""

    n: int = 0
    p50: float | None = None
    p95: float | None = None
    causes: Mapping[str, float] = field(default_factory=dict)  #: The sum over all of them.

    @staticmethod
    def of(waits: Iterable[Wait | None]) -> Spread:
        known = [wait for wait in waits if wait is not None]
        times = [wait.ms for wait in known]
        return Spread(len(known), percentile(times, 0.5), percentile(times, 0.95), summed(known))

    @property
    def most(self) -> str | None:
        """The cause that held the most time."""
        return max(self.causes, key=lambda cause: self.causes[cause]) if self.causes else None

    def shares(self) -> list[tuple[str, float]]:
        """Each cause and its part of the whole, the largest first. Causes of nothing are left out."""
        whole = sum(self.causes.values())
        parts = sorted(self.causes.items(), key=lambda one: -one[1])
        return [(cause, ms / whole) for cause, ms in parts if ms > 0] if whole > 0 else []


@dataclass(frozen=True)
class Summary:
    """The waits of many requests, of one session or of one benchmark condition."""

    requests: int
    first_sent: Spread
    first_done: Spread
    later: Spread
    total: Spread  #: Only of requests that were finished. One that fails early would look fast.
    after_done: Spread = Spread()

    @property
    def later_causes(self) -> Mapping[str, float]:
        return self.later.causes

    @property
    def most_between_screen_and_step(self) -> str | None:
        return self.later.most


def summary(requests: Sequence[Waited]) -> Summary:
    """Puts the requests together."""
    return Summary(
        len(requests),
        Spread.of(one.first_sent for one in requests),
        Spread.of(one.first_done for one in requests),
        Spread.of(wait for one in requests for wait in one.later),
        Spread.of(one.total for one in requests if one.ended == "done"),
        Spread.of(wait for one in requests for wait in one.after_done),
    )


def told(found: Summary) -> str:
    """One line for the log about a session."""
    if not found.first_sent.n:
        return f"{found.requests} requests" + (", no step" if found.requests else "")
    parts = [
        f"{found.requests} requests",
        f"first step sent {_both(found.first_sent)}",
        f"done {_both(found.first_done)}",
        f"screen to next step {_both(found.later, f', {found.later.n} steps')}",
        f"step done to next step {_both(found.after_done)}",
        f"finished {_both(found.total)}",
    ]
    most = found.later.shares()[:1]
    mostly = f"; between screen and step mostly {most[0][0]} ({most[0][1]:.0%})" if most else ""
    return ", ".join(parts) + mostly


def told_one(waited: Waited) -> str:
    """One line for the log about a request."""
    later = ", ".join(_one(wait) for wait in waited.later[:8]) or "none"
    after = ", ".join(f"{wait.ms:.0f} ms" for wait in waited.after_done[:8]) or "none"
    return (
        f"first step sent {_one(waited.first_sent)}, done {_one(waited.first_done)}, "
        f"next step {later}, since the step before was done {after}, "
        f"ended {_one(waited.total)}, {waited.steps} steps"
    )


def _one(wait: Wait | None) -> str:
    if wait is None:
        return "none"
    causes = sorted(wait.causes.items(), key=lambda one: -one[1])
    inside = ", ".join(f"{cause} {ms:.0f}" for cause, ms in causes if ms >= 0.5)
    return f"{wait.ms:.0f} ms" + (f" ({inside})" if inside else "")


def _both(spread: Spread, more: str = "") -> str:
    if spread.p50 is None or spread.p95 is None:
        return "none"
    return f"{spread.p50:.0f} ms (p95 {spread.p95:.0f} ms{more})"
