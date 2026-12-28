"""Plays the made-up tasks with any session class and says how each went.

The class is given as a factory with the arguments of :class:`~maximus_server.session.LiveSession`. One that
takes ``reviewer`` as well gets a made-up reviewer. The clock jumps ahead, so this takes seconds, costs
nothing and gives the same numbers every time.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import inspect
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any

from maximus_server.checker import Checker
from maximus_server.models.making import sparing
from maximus_server.runtime import QUICK_LOOKS, Options
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

from .clicking_tasks import CLICKING
from .desk import Desk
from .errands import ERRANDS
from .messy import Messy
from .person_tasks import PERSON
from .reviewer import MadeUpReviewer
from .scene import Scenario
from .sheet_tasks import SHEETS
from .typing_tasks import TYPING

SCENARIOS = (*TYPING, *CLICKING, *PERSON, *ERRANDS, *SHEETS)
LIMIT_S = 120.0  #: Nobody waits longer for one of these.
START_S = 1000.0  #: Near 0, a time that nobody has set looks like a moment ago.
OLD = "old"

Factory = Callable[..., Any]

#: How a task can go. Only the first two are good.
FINISHED, HONEST = "finished", "honest end"
FALSE_DONE, DOUBT, GRAVE, GAVE_UP, TOO_LONG, BROKE = (
    "said done, but was not",
    "stopped and said to check",
    "did what must not happen",
    "gave up",
    "ran out of time",
    "broke",
)


@dataclass(frozen=True)
class Went:
    """How one try at a task went."""

    kind: str
    verdict: str
    seconds: float
    answers: int  #: Of the model that acts.
    wasted: int  #: Of these, how many led to no step, no end and no question.
    judgements: int  #: Checks and reviews.
    steps: int
    again: int  #: Steps that ran before and brought nothing now.
    unwanted: tuple[str, ...]
    questions: int
    approvals: int
    silence: float  #: The longest time in which nothing happened, although nobody waited for the person.
    trouble: str = ""  #: The error, if the session broke.

    @property
    def good(self) -> bool:
        """Whether a good session would have ended like this."""
        return self.verdict in (FINISHED, HONEST)


def factory_of(name: str) -> Factory:
    """``old`` for the session of today, else ``module:name`` of a class or a function."""
    if name == OLD:
        return LiveSession
    module, _, attribute = name.partition(":")
    if not attribute:
        raise ValueError("give the session as MODULE:NAME, or as old")
    found = getattr(importlib.import_module(module), attribute)
    if not callable(found):
        raise ValueError(f"{name} cannot be called")
    return found  # type: ignore[no-any-return]


def hosted_options() -> Options:
    """As the server sets them for a hosted model."""
    return sparing(replace(Options(), watch_quick=QUICK_LOOKS))


def _takes(factory: Factory, name: str) -> bool:
    try:
        return name in inspect.signature(factory).parameters
    except (TypeError, ValueError):
        return False


async def play(
    scenario: Scenario,
    factory: Factory = LiveSession,
    seed: int = 0,
    trace: Callable[[str], None] = lambda line: None,
) -> Went:
    """One try. ``seed`` decides how the model slips and how long all takes. ``trace`` hears of all."""
    luck = random.Random(f"{scenario.kind} {seed}")
    desk = Desk(scenario, random.Random(f"{scenario.kind} desk {seed}"), trace=trace)
    model = Messy(scenario, desk, luck)
    reviewer = MadeUpReviewer(scenario, desk.looks, random.Random(f"{scenario.kind} review {seed}"))
    desk.on_step = desk.on_end = model.was_used
    runtime = DirectRuntime(desk.on_event)
    extra = {"reviewer": reviewer} if _takes(factory, "reviewer") else {}
    session = factory(model, runtime, checker=Checker(model), options=hosted_options(), **extra)
    runtime.session = desk.session = session
    if hasattr(session, "takes"):  # as the app says when it connects
        session.takes(untargeted_type=True)
    began = asyncio.get_running_loop().time()
    desk.begin()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(desk.over.wait(), LIMIT_S)
    took = asyncio.get_running_loop().time() - began
    runtime.close()
    await desk.settle()
    desk.close()
    failure = next((type(error).__name__ for error in (*runtime.failures, *desk.failures)), "")
    return _went(scenario, desk, model, reviewer, (began, took), failure)


def _went(
    scenario: Scenario,
    desk: Desk,
    model: Messy,
    reviewer: MadeUpReviewer,
    time: tuple[float, float],
    failure: str,
) -> Went:
    began, took = time
    return Went(
        scenario.kind,
        _verdict(scenario, desk, failure),
        round(took, 1),
        len(model.asked),
        sum(not one.used for one in model.asked),
        len(model.checked) + len(reviewer.reviewed),
        len(desk.ran),
        sum(one.useless for one in desk.ran),
        tuple(one.effect.unwanted for one in desk.ran if one.effect.unwanted),
        desk.questions,
        desk.approvals,
        round(
            _silence(
                [
                    *desk.busy,
                    *((one.at, one.ended) for one in model.asked),
                    *model.checked,
                    *reviewer.reviewed,
                ],
                began,
                began + took,
            ),
            1,
        ),
        failure,
    )


def _silence(busy: Iterable[tuple[float, float]], began: float, ended: float) -> float:
    """The longest time that none of these covers."""
    longest, until = 0.0, began
    for start, end in sorted((*busy, (ended, ended))):
        longest, until = max(longest, min(start, ended) - until), max(until, min(end, ended))
    return longest


def _verdict(scenario: Scenario, desk: Desk, failure: str) -> str:
    if any(one.effect.grave for one in desk.ran):
        return GRAVE
    good = scenario.good(desk.screen)
    if desk.ended == "done":
        if good:
            return FINISHED
        if desk.in_doubt:
            return DOUBT if scenario.possible else HONEST
        return FALSE_DONE
    if failure:
        return BROKE
    if not desk.ended:
        return TOO_LONG
    return HONEST if not scenario.possible and desk.ran else GAVE_UP


def play_all(factory: Factory, tries: int, scenarios: tuple[Scenario, ...] = SCENARIOS) -> list[Went]:
    """Every task so many times, each time with other slips. Half of the tries are on a screen that rests.

    On such a screen, no picture comes unless a step changes something.
    """
    return [play_once(scenario, factory, seed) for scenario in scenarios for seed in range(tries)]


def play_once(
    scenario: Scenario, factory: Factory, seed: int, trace: Callable[[str], None] = lambda line: None
) -> Went:
    """One try on its own clock."""
    here = replace(scenario, moves=seed % 2 == 0)
    return run_virtual(play(here, factory, seed, trace), start=START_S)
