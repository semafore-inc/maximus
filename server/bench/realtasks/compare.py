"""Finds each run in the log of its server and puts the servers next to each other."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from bench.replay.log_lines import NoTimes
from bench.replay.requests import Request, read_requests
from bench.replay.where import UNEXPLAINED, where_time_went

from .runs import Run

USD_FOR_ONE = 0.00013  #: One answer of DeepSeek without thinking, by the logs of 27 December 2026.
NOT_THERE = "not in the log"
UNKNOWN = "?"

Read = Callable[[Run], tuple[Request, ...]]


@dataclass(frozen=True)
class Result:
    """One run, as the person and the log say."""

    run: Run
    requests: tuple[Request, ...]

    @property
    def known(self) -> bool:
        """Whether the log says what the model answered. Without that, no number of it means anything."""
        return bool(self.requests) and all(one.answers for one in self.requests)

    @property
    def answers(self) -> int:
        """Of the model that acts."""
        return sum(len(one.answers) for one in self.requests)

    @property
    def wasted(self) -> int:
        """Of these, how many led to nothing."""
        return sum(sum(one.led_to_nothing.values()) for one in self.requests)

    @property
    def seconds(self) -> float:
        """From the first words to the last end."""
        return self.requests[-1].ended - self.requests[0].began if self.requests else 0.0

    @property
    def unexplained(self) -> float:
        """Seconds in which the log shows no reason to wait."""
        return sum(where_time_went(one).parts.get(UNEXPLAINED, 0.0) for one in self.requests)

    @property
    def questions(self) -> int:
        """How often the person was asked something."""
        return sum(one.questions for one in self.requests)

    @property
    def approvals(self) -> int:
        """How often the computer wanted a yes."""
        return sum(step.asked is not None for one in self.requests for step in one.steps)

    @property
    def _missing(self) -> int:
        """Answers without a price in the log, apart from those with thinking."""
        return sum(
            sum(paid.usd is None and not paid.thinking for paid in one.paid)
            if one.paid
            else len(one.answers) + len(one.checks) + one.looks
            for one in self.requests
        )

    @property
    def unpriced(self) -> int:
        """Answers with thinking whose price the log does not say. Nobody has measured what one costs."""
        return sum(
            sum(paid.usd is None and paid.thinking for paid in one.paid) if one.paid else len(one.reviews)
            for one in self.requests
        )

    @property
    def estimated(self) -> bool:
        """Whether a part of the cost is not in the log."""
        return self._missing > 0

    @property
    def cost(self) -> float:
        """In USD, without :attr:`unpriced`. Others without a price count as one of DeepSeek."""
        return sum(one.cost for one in self.requests) + self._missing * USD_FOR_ONE


def from_log(run: Run) -> tuple[Request, ...]:
    """The requests of the log in the time of a run."""
    with Path(run.log).expanduser().open(encoding="utf-8", errors="replace") as lines:
        return read_requests(lines, run.began, run.ended)


def results(runs: Iterable[Run], read: Read = from_log) -> tuple[Result, ...]:
    """Raises :class:`~bench.replay.log_lines.NoTimes` or :class:`OSError` if a log cannot be used."""
    return tuple(Result(run, read(run)) for run in runs)


def _usd(usd: float, estimated: bool, unpriced: int) -> str:
    more = f" and {unpriced} with thinking, price unknown" if unpriced else ""
    return f"{'about ' if estimated else ''}{usd:.4f} USD{more}"


def _cells(one: Result) -> tuple[str, ...]:
    finished = "yes" if one.run.finished else "no"
    if not one.requests:
        return (finished, NOT_THERE, *[UNKNOWN] * 7)
    said, seconds = ", ".join(request.outcome for request in one.requests), f"{one.seconds:.0f} s"
    if not one.known:
        return (finished, said, seconds, *[UNKNOWN] * 6)
    return (
        finished, said, seconds, f"{one.unexplained:.0f} s", str(one.answers), str(one.wasted),
        str(one.questions), str(one.approvals), _usd(one.cost, one.estimated, one.unpriced),
    )  # fmt: skip


def _shared(some: Sequence[Result]) -> tuple[str, ...]:
    """The tasks that the log of every server knows."""
    servers = {one.run.server for one in some}
    known = {(one.run.task, one.run.server) for one in some if one.known}
    tasks = dict.fromkeys(one.run.task for one in some)
    return tuple(task for task in tasks if all((task, server) in known for server in servers))


def _sum(server: str, some: Sequence[Result], shared: Sequence[str]) -> tuple[str, ...]:
    """One run of each shared task, on average. So a run that is missing makes nobody look faster."""
    mine = [one for one in some if one.run.server == server]
    finished = f"{sum(one.run.finished for one in mine)} of {len(mine)}"
    if not shared:
        return ("all", server, finished, "", *[UNKNOWN] * 7)
    runs = [[one for one in mine if one.run.task == task and one.known] for task in shared]

    def added(value: Callable[[Result], float]) -> float:
        return sum(mean(value(one) for one in tries) for tries in runs)

    counted = [one for tries in runs for one in tries]
    return (
        "all", server, finished, f"{len(shared)} tasks counted",
        f"{added(lambda one: one.seconds):.0f} s", f"{added(lambda one: one.unexplained):.0f} s",
        f"{added(lambda one: one.answers):.0f}", f"{added(lambda one: one.wasted):.0f}",
        f"{added(lambda one: one.questions):.0f}", f"{added(lambda one: one.approvals):.0f}",
        _usd(
            added(lambda one: one.cost), any(one.estimated for one in counted),
            sum(one.unpriced for one in counted),
        ),
    )  # fmt: skip


HEAD = (
    "task", "server", "finished", "the server said", "time", "of it unexplained", "answers", "wasted",
    "questions", "approvals", "cost",
)  # fmt: skip


def table(some: Sequence[Result]) -> str:
    """The servers below each other for each task, and a sum for each."""
    tasks = dict.fromkeys(one.run.task for one in some)
    servers = dict.fromkeys(one.run.server for one in some)
    rows = [
        (task, server, *_cells(one))
        for task in tasks
        for server in servers
        for one in some
        if (one.run.task, one.run.server) == (task, server)
    ]
    shared = _shared(some)
    rows += [_sum(server, some, shared) for server in servers]
    rule = ("---",) * len(HEAD)
    return "\n".join(f"| {' | '.join(row)} |" for row in (HEAD, rule, *rows))


__all__ = ["NoTimes", "Result", "results", "table"]
