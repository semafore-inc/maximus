"""Where the time of a request went, second by second. What nothing in the log explains is said to be so."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import pairwise

from .requests import Answer, Request

SHORT_S = 1.0  #: A gap shorter than this is not worth a line.
UNEXPLAINED = "unexplained"
#: What the server writes down when nothing in particular held a question.
NO_CAUSES = frozenset({"no_cause", "undecided"})


@dataclass(frozen=True)
class Gap:
    """A time in which nothing happened, and what came before."""

    at: float
    seconds: float
    after: str


@dataclass(frozen=True)
class Spent:
    """The parts sum up to the total."""

    total: float
    parts: Mapping[str, float]
    gaps: tuple[Gap, ...] = ()


def _busy(request: Request) -> list[tuple[float, float, str]]:
    """What was going on, the most telling first: where two overlap, the first one counts."""
    asked = [(s.sent, s.ended, "approval") for s in request.steps if s.asked]
    steps = [(s.sent, s.ended, "device") for s in request.steps if not s.asked]
    model = [(a.asked, a.ended, "model") for a in request.answers]
    looks = [(start, end, "looks at the screen") for start, end in request.look_times]
    reviews = [(one.at - one.ms / 1000, one.at, "review") for one in request.reviews]
    return [*asked, *steps, *model, *looks, *reviews]


def where_time_went(request: Request) -> Spent:
    """Every moment from the first words to the end belongs to one part."""
    busy = _busy(request)
    marks = {request.began, request.ended, *(check.at for check in request.checks)}
    marks |= {edge for start, end, _ in busy for edge in (start, end)}
    edges = sorted(edge for edge in marks if request.began <= edge <= request.ended)
    parts: dict[str, float] = {}
    gaps: list[Gap] = []
    for start, end in pairwise(edges):
        name = next((what for a, b, what in busy if a <= start and end <= b), None)
        if name is None:
            name = _idle(request, start, end)
            if name == UNEXPLAINED:
                gaps.append(Gap(start, end - start, _before(request, start)))
        parts[name] = parts.get(name, 0.0) + end - start
    order = sorted(parts.items(), key=lambda one: -one[1])
    return Spent(request.ended - request.began, dict(order), tuple(gaps))


def _last(answers: Iterable[Answer], at: float) -> Answer | None:
    before = [answer for answer in answers if answer.ended <= at]
    return before[-1] if before else None


def _idle(request: Request, start: float, end: float) -> str:
    """Why nobody did anything between two events."""
    last = _last(request.answers, start)
    if any(abs(check.at - end) < 1e-6 for check in request.checks):
        return "check"
    if (
        last is not None
        and last.kind == "ask"
        and not any(last.ended < s.ended <= start for s in request.steps)
    ):
        return "the person's turn"
    if last is not None and last.kind == "done":
        return "after 'done'"
    following = next((answer for answer in request.answers if answer.asked >= end - 1e-6), None)
    held = dict(following.held) if following is not None else {}
    known = max((s for name, s in held.items() if name not in NO_CAUSES), default=0.0)
    watched = any(abs(a - end) < 1e-6 or abs(b - start) < 1e-6 for a, b in request.look_times)
    if watched or known >= (end - start) * 0.8:
        return "watching the screen" if watched else "held by the server"
    return "short gaps" if end - start < SHORT_S else UNEXPLAINED


def _before(request: Request, at: float) -> str:
    """The last thing before a gap, without a word of the person or the screen."""
    events = [(a.ended, f"answer ({a.kind})") for a in request.answers]
    events += [(s.ended, f"step {s.id}: {s.kind}, {s.status}") for s in request.steps]
    events += [(c.at, f"check of {c.id}: {c.answer}") for c in request.checks]
    before = [one for one in events if one[0] <= at + 1e-6]
    return max(before, key=lambda one: one[0])[1] if before else "the first words"
