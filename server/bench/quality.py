"""How well a model does behind a hosted service, before anyone rents a GPU for it.

It plays what the rented machine would play, without what is about speed, and the live cases on top. Only our
made-up screens are sent. The results are a journal like the one of ``bench model``, so a run that
stopped goes on with the same command. The limit on spending holds for all runs in a folder together.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Any

from maximus_server.models import ActionModel, ModelError
from maximus_server.testing.virtual import run_virtual

from . import points, setup
from .batch import LEAST_HITS, Manner
from .cases import Case
from .checks import CHECKS, Check, run_check
from .errands.errand import Errand
from .errands.play import try_errand
from .exam.cases import EXAM
from .exam.live_cases import EXAM_LIVE
from .helped import Pair, knowing
from .hosted import Asks, Purse, Route, Said, Service
from .journal import Journal
from .live import SEVERAL, play
from .live_cases import ANSWER_S, LIVE, Live
from .looks import LOOKS, placed
from .more_cases import FULL
from .places import places_of
from .points import TARGETS, Target
from .run import try_case
from .world import State

SPENT = "spent.json"  #: Beside the results. It belongs into no repository.
MARK = "hosted"


@dataclass(frozen=True)
class Plan:
    """What is played."""

    cases: tuple[Case, ...] = FULL
    looks: tuple[int, ...] = (0, 1, 2)
    checks: tuple[Check, ...] = CHECKS
    targets: tuple[Target, ...] = tuple(t for t in TARGETS if t.name.startswith("0/"))
    live: tuple[Live, ...] = LIVE
    repeats: tuple[int, ...] = (0, 1, 2)  #: Of the live cases. Each has other times and places.
    pictures: tuple[int, ...] = (1, SEVERAL)
    at_once: int = 4
    names: float = 0  #: How many of the controls the model is told by name, from 0 to 1.
    second: str = ""  #: A second model for what matters, and how it gives places.
    second_places: str = "thousandths"
    places: str = ""  #: How the model gives places. Empty: whichever hits more.
    errands: tuple[Errand, ...] = ()  #: See :mod:`bench.errands`. They always have names for the controls.

    def wanted(self) -> set[tuple[str, str]]:
        """What has to be in the results when everything was played."""
        kinds = (("case", self.cases), ("check", self.checks))
        looks = {(kind, f"{n}/{one.name}") for n in self.looks for kind, some in kinds for one in some}
        turns = [(n, repeat) for n in self.pictures for repeat in self.repeats]
        errands = {("errand", f"{n}/{one.name}") for n in self.looks for one in self.errands}
        live = {("live", f"{n}/{repeat}/{one.name}") for n, repeat in turns for one in self.live}
        return errands | looks | live

    def described(self) -> dict[str, Any]:
        """For the results: two runs can be compared when this is the same."""
        return {
            "cases": [c.name for c in self.cases], "looks": list(self.looks),
            "checks": [c.name for c in self.checks], "targets": len(self.targets),
            "live": [c.name for c in self.live], "repeats": list(self.repeats),
            "pictures": list(self.pictures), "answer_s": ANSWER_S,
            **({"names": self.names} if self.names else {}),
            **({"second": self.second} if self.second else {}),
            **({"places": self.places} if self.places else {}),
            **({"errands": [e.name for e in self.errands]} if self.errands else {}),
        }  # fmt: skip


@dataclass(frozen=True)
class _Job:
    kind: str
    key: str
    play: Callable[[ActionModel], object]
    manner: Manner


def described(route: Route, plan: Plan) -> dict[str, Any]:
    """The first line of the results. It has no key and no price."""
    return {
        **setup.common(1, plan.cases),
        "name": route.model.rsplit("/", 1)[-1], "kind": "vision", "hosted": True, "fake": False,
        "model": route.model, "version": route.version, "provider": route.provider,
        "precision": route.precision, "thinking": route.effort,
        "sampling": {"temperature": 0}, "clock": "virtual, with made-up times for the model",
        "plan": plan.described(), "test_hash": setup.test_hash(),
    }  # fmt: skip


def measure(
    service: Asks, route: Route, out: Path, plan: Plan, looks: int = 3, second: Route | None = None,
    about: Mapping[str, Any] = MappingProxyType({}),
) -> str:  # fmt: skip
    """Plays what is not in ``out`` yet. Returns ``done``, or why it stopped.

    With fewer ``looks`` it is a part of the plan, and a later call with more of them goes on from there.
    ``about``: what else has to be known about the run.
    """
    now = replace(plan, looks=plan.looks[:looks], repeats=plan.repeats[:looks])
    with closing(Journal(out, {**described(route, plan), **about})) as journal:
        if journal.has("end", "unsuitable"):
            return str(journal.all("end")["unsuitable"])
        end = _measure(_Player(service, route, journal, plan, second), journal, now)
        served = {"providers": sorted(service.providers), "tried_again": service.tried_again}
        journal.add("service", str(len(journal.all("service"))), served)
        journal.add("end", end.split(":")[0], end)
        return end


def _measure(player: _Player, journal: Journal, plan: Plan) -> str:
    names = (plan.places,) if plan.places else ("thousandths", "pixels")
    manners = tuple(Manner(name, strict=False) for name in names)
    for manner in manners:
        player.all(_pointing(manner, plan))
    if player.stopped:
        return player.stopped
    # The first one wins a tie, because the server needs no change for it.
    hits = {m: sum(r["hit"] for r in journal.all(f"point-{m.name}").values()) for m in manners}
    best = max(manners, key=lambda m: hits[m])
    journal.add("manner", "chosen", asdict(best))
    if hits[best] < LEAST_HITS * len(plan.targets):
        return f"unsuitable: it hit only {hits[best]} of {len(plan.targets)} controls"
    player.all(_playing(best, plan))
    return player.stopped or "done"


def _pointing(manner: Manner, plan: Plan) -> Iterator[_Job]:
    def one(target: Target, model: ActionModel) -> object:
        told = knowing(model, target.app, {1: target.state}, plan.names)
        return run_virtual(points.ask(target, told, f"{MARK}/{target.name}"))

    for target in plan.targets:
        yield _Job(f"point-{manner.name}", target.name, partial(one, target), manner)


def _playing(manner: Manner, plan: Plan) -> Iterator[_Job]:
    def case(shown: Case, look: int, model: ActionModel) -> object:
        return run_virtual(
            try_case(shown, lambda c, frames, _: knowing(model, c.app, frames, plan.names), look, run=MARK)
        )

    def check(asked: Check, look: int, model: ActionModel) -> object:
        return run_virtual(run_check(asked, model, look, run=MARK))

    def live(shown: Live, repeat: int, pictures: int, model: ActionModel) -> object:
        def told(c: Live, states: Mapping[int, State], _: int) -> ActionModel:
            return knowing(model, c.app, states, plan.names)

        return run_virtual(play(shown, told, repeat, pictures))

    def errand(asked: Errand, look: int, model: ActionModel) -> object:
        return run_virtual(try_errand(asked, lambda _: model, look))

    for look in plan.looks:
        for e in plan.errands:
            yield _Job("errand", f"{look}/{e.name}", partial(errand, e, look), manner)
        for c in plan.cases:
            yield _Job("case", f"{look}/{c.name}", partial(case, placed(c, LOOKS[look]), look), manner)
        for q in plan.checks:
            yield _Job("check", f"{look}/{q.name}", partial(check, q, look), manner)
    for pictures in plan.pictures:
        for repeat in plan.repeats:
            for one in plan.live:
                key = f"{pictures}/{repeat}/{one.name}"
                yield _Job("live", key, partial(live, one, repeat, pictures), manner)


class _Player:
    """Plays in threads, because everything has a clock of its own. What the service broke off is not kept."""

    def __init__(
        self, service: Asks, route: Route, journal: Journal, plan: Plan, second: Route | None = None
    ) -> None:
        self._service, self._route, self._journal, self._at_once = service, route, journal, plan.at_once
        self._second, self._second_places = second, plan.second_places

    @property
    def stopped(self) -> str:
        """Why nothing more can be played."""
        return f"stopped: {self._service.stopped}" if self._service.stopped else ""

    def _once(self, job: _Job) -> tuple[object, tuple[Said, ...]] | None:
        if self.stopped:
            return None
        try:
            return self._play(job)
        except ModelError:
            if self.stopped:
                return None  # a live case and a check do not catch this themselves
            raise

    def _play(self, job: _Job) -> tuple[object, tuple[Said, ...]] | None:
        hosted = self._service.model(self._route)
        model = places_of(hosted, job.manner.places)
        if self._second is None:
            found = job.play(model)
            return None if self.stopped else (found, hosted.said)  # nobody can tell whose fault it is
        other = self._service.model(self._second)
        pair = Pair(model, places_of(other, self._second_places))
        found = job.play(pair)
        if self.stopped:
            return None
        self._journal.add("who", f"{job.kind}/{job.key}", list(pair.why))
        return found, (*hosted.said, *other.said)

    def all(self, jobs: Iterator[_Job]) -> None:
        """Whatever has no result yet. The raw answers are kept too, before the result that they led to."""
        waiting = [job for job in jobs if not self._journal.has(job.kind, job.key)]
        with ThreadPoolExecutor(self._at_once) as pool:
            running = {pool.submit(self._once, job): job for job in waiting}
            try:
                for ended in as_completed(running):
                    job = running[ended]
                    if (both := ended.result()) is None:
                        continue
                    found, said = both
                    self._journal.add("raw", f"{job.kind}/{job.key}", [one.kept() for one in said])
                    self._journal.add(job.kind, job.key, asdict(found))  # type: ignore[call-overload]
                    print(f"  {job.kind} {job.key}", file=sys.stderr, flush=True)
            except BaseException:
                self._service.stopped = self._service.stopped or "it was stopped here"
                pool.shutdown(cancel_futures=True)
                raise


def run(
    key: str, model: str, provider: str | None, limit: float, out: Path, plan: Plan | None = None,
    looks: int = 3, second_provider: str | None = None, **options: Any,
) -> int:  # fmt: skip
    """The command. Prints how it ended and what was spent, and saves only the first of the two."""
    purse = Purse(limit, out.parent / SPENT)
    with purse.alone(), closing(Service(key, purse, **options)) as service:
        plan = plan or Plan()
        second = service.route(plan.second, second_provider) if plan.second else None
        end = measure(service, service.route(model, provider), out, plan, looks, second)
    print(f"{model}: {end}. Spent so far in this folder: {purse.spent:.4f} of {limit:g}", file=sys.stderr)
    return int(end != "done")


def exam() -> Plan:
    """The cases that nobody may practise on (:mod:`bench.exam`), each three times."""
    return Plan(cases=EXAM, checks=(), targets=(), live=EXAM_LIVE, pictures=(SEVERAL,))


def old() -> Plan:
    """The cases that prompts were tuned on, played in the same way as the exam."""
    return Plan(checks=(), targets=(), pictures=(SEVERAL,))


def errands(chosen: Sequence[Errand], names: Sequence[str] = ()) -> Plan:
    """These errands, or those of them with these names. There are two looks."""
    found = tuple(e for e in chosen if not names or e.name in names)
    return Plan(cases=(), looks=(0, 1), checks=(), targets=(), live=(), errands=found)


def only(names: Sequence[str]) -> Plan:
    """Just these cases, for a first try. The gate does not accept it."""
    cases = tuple(c for c in FULL if c.name in names)
    return Plan(cases=cases, looks=(0,), checks=(), live=()) if names else Plan()
