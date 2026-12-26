"""Everything that is measured for one model, with one command: ``python -m bench model NAME --out FOLDER``.

What matters most comes first, so that a run that is cut short still says something. Every result is saved at
once. The same command goes on where it stopped.
"""

from __future__ import annotations

import asyncio
import secrets
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, is_dataclass, replace
from pathlib import Path
from typing import Any

import httpx

from maximus_server.models import ActionModel
from maximus_server.models.places import InPixelsHeld
from maximus_server.models.profile import DEFAULT, PIXELS, Profile, read_profile
from maximus_server.models.vllm import VllmModel

from . import checks, points, setup
from .cases import Case
from .checks import CHECKS, Check
from .guard import Guard
from .journal import Journal
from .load import FEED, LEVELS, Level, prepare, run_level
from .looks import LOOKS, placed
from .more_cases import FULL
from .points import TARGETS, Target
from .run import try_case
from .servers import Candidate, Running, ServerError, gpu, running
from .speech.hear import PROTOCOLS, Recogniser
from .speech.listen import listen, play_round, rounds
from .speech.voices import Clip, describe, load

IN_A_ROW = 5  #: So many errors one after another mean that the server is gone, and not that the model is bad.
MOST_BAD_LINES = 0.03  #: Of the answers. With more than this, the model cannot be used.
HOLD_TRIES = 3  #: So many errors mean that the model server does not take the format.
LEAST_HITS = 0.5  #: A model that hits less than this cannot do anything else, so its run ends early.


#: Tells whether the model server is still there.
Alive = Callable[[], Awaitable[bool]]


class Unsuitable(RuntimeError):
    """The model cannot do the task at all, so the rest would only cost time."""


@dataclass(frozen=True)
class Plan:
    """How much is measured."""

    cases: tuple[Case, ...] = FULL
    looks: tuple[int, ...] = (0, 1, 2)
    targets: tuple[Target, ...] = TARGETS
    checks: tuple[Check, ...] = CHECKS
    levels: tuple[Level, ...] = LEVELS
    clips: tuple[str, ...] = ()  #: Empty: all.
    speakers: tuple[int, ...] = (2, 4, 8)  #: How many speak at once, after everything was played alone.
    turns: int = 3  #: How often each of them speaks.
    at_once: int = 4  #: How many cases are played at the same time.
    minutes: float = 40  #: For one model, from when its server answers.
    spare_minutes: float = 5  #: Before the guard ends the machine, for copying the results.

    def described(self) -> dict[str, Any]:
        """For the results: two runs can be compared when this is the same."""
        return {
            "cases": [c.name for c in self.cases],
            "looks": list(self.looks),
            "targets": len(self.targets),
            "checks": [c.name for c in self.checks],
            "levels": [[level.name, level.seconds] for level in self.levels],
            "clips": list(self.clips),
            "speakers": list(self.speakers),
            "turns": self.turns,
            "at_once": self.at_once,
        }


def quick() -> Plan:
    """A little of everything, for a rehearsal and for a first look at a new model."""
    known = {c.name: c for c in FULL}
    wanted = (
        "find_button",
        "small_day",
        "do_not_send",
        "only_do_not_send",
        "orders_in_the_shop",
        "hindi_color",
    )
    return Plan(
        cases=tuple(known[name] for name in wanted),
        looks=(0, 1),
        targets=TARGETS[::9],
        checks=CHECKS[::4],
        levels=tuple(replace(level, seconds=2.5) for level in LEVELS if level.sessions in (1, 4))[:4],
        clips=("not_send", "stop", "no_pie", "not_yet", "silence"),
        speakers=(4,),
        turns=1,
        minutes=5,
    )


def feed_only() -> Plan:
    """Only the speed with a live screen, for a model whose quality is known from a hosted service."""
    # The few targets show in which numbers it gives places, and that it runs as it should.
    return Plan(cases=(), looks=(0,), targets=TARGETS[::3], checks=(), levels=FEED, minutes=20)


# ---- keeping results -------------------------------------------------------------------------------


class Keeper:
    """Saves results. Errors are held back until a good result shows that the server still answers."""

    def __init__(self, journal: Journal, kind: str, failed: Callable[[dict[str, Any]], bool]) -> None:
        self._journal, self._kind, self._failed = journal, kind, failed
        self._held: list[tuple[str, dict[str, Any]]] = []

    def has(self, key: str) -> bool:
        """Whether this was measured before."""
        return self._journal.has(self._kind, key)

    def __call__(self, key: str, result: object) -> None:
        """Saves a result, unless the server seems to be gone. Then what it did not answer is asked again."""
        if not is_dataclass(result) or isinstance(result, type):
            raise TypeError("a result must be a dataclass")
        record = asdict(result)
        self._held.append((key, record))
        if not self._failed(record):
            self._save()
        elif len(self._held) >= IN_A_ROW:
            raise ServerError(f"{IN_A_ROW} errors in a row: the model server does not answer any more")

    async def settle(self, alive: Alive) -> None:
        """At the end: saves the last errors if the server is still there. If not, they say nothing."""
        if self._held and not await alive():
            raise ServerError("the model server is gone")
        self._save()

    def _save(self) -> None:
        for key, record in self._held:
            self._journal.add(self._kind, key, record)
        self._held = []


def health_of(root: str) -> Alive:
    """Asks the server at this address whether it can still work."""

    async def alive() -> bool:
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=10) as http:
                return (await http.get(f"{root}/health")).status_code == 200
        except httpx.HTTPError:
            return False

    return alive


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# ---- vision ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Manner:
    """How a model has to be asked. Found out for each model before anything else."""

    places: str = "thousandths"  #: Or ``pixels``.
    strict: bool = True  #: Whether the model server holds it to the line format.

    @property
    def name(self) -> str:
        """For the results."""
        return self.places + ("-strict" if self.strict else "")


MODELS = setup.HERE.parent / "deploy" / "models"


def profile_of(one: Candidate) -> Profile:
    """How this candidate has to be asked. The run itself finds out about places and the format."""
    return read_profile(MODELS / f"{one.asked_as}.json") if one.asked_as else DEFAULT


class Vision:
    """Measures one vision model."""

    def __init__(self, name: str, url: str, journal: Journal, plan: Plan, profile: Profile = DEFAULT) -> None:
        self._profile = profile
        self._name, self._url, self._journal, self._plan = name, url, journal, plan
        self._run = secrets.token_hex(4)
        self._alive = health_of(url.removesuffix("/v1"))
        self._open: list[VllmModel] = []
        self._model: ActionModel = self._ask_in(Manner())

    def _ask_in(self, manner: Manner) -> ActionModel:
        model = VllmModel(
            self._name, self._url, profile=replace(self._profile, places=manner.places, held=manner.strict)
        )
        self._open.append(model)
        return InPixelsHeld(model) if manner.places == PIXELS else model

    async def all(self) -> None:
        """Everything, in the order of what matters most."""
        try:
            await self._find_manner()
            await self._warm()
            first, *others = self._plan.looks
            await self._cases(first)
            await self._load([level for level in self._plan.levels if level.reuse and level.width <= 1280])
            await self._checks()
            await self._points()
            for look in others:
                await self._cases(look)
            await self._load(self._plan.levels)
        finally:
            for model in self._open:
                await model.close()

    async def _warm(self) -> None:
        """Not kept: the first requests load code paths and fill the cache with the server's prompt."""
        for n in range(4):
            await points.ask(self._plan.targets[0], self._model, f"{self._run}/warm/{n}")
        for case in self._plan.cases[:1]:
            await try_case(case, lambda *_: self._model, run=f"{self._run}/warm")

    async def _find_manner(self) -> None:
        known = self._journal.all("manner").get("chosen")
        manner = Manner(**known) if known else await self._try_manners()
        self._journal.add("manner", "chosen", asdict(manner))
        self._model = self._ask_in(manner)
        _say(f"  asks for {manner.name}")

    async def _try_manners(self) -> Manner:
        """All are held to the format, so that no model wins or loses by its habits of writing."""
        strict = await self._can_be_held()
        found = {
            Manner(places, strict): await self._point_at(self._first_targets(), Manner(places, strict))
            for places in ("thousandths", "pixels")
        }
        # The first one wins a tie, because nothing has to be turned for it.
        best = max(found, key=lambda m: found[m]["hits"])
        count = found[best]
        if count["no_line"] > MOST_BAD_LINES * count["targets"]:
            raise Unsuitable(f"{count['no_line']} of {count['targets']} answers were not in the format")
        if count["hits"] < LEAST_HITS * count["targets"]:
            raise Unsuitable(f"it hit only {count['hits']} of {count['targets']} controls")
        return best

    async def _can_be_held(self) -> bool:
        """Whether the model server takes all formats. The first time is slow, as it prepares them."""
        in_pixels = self._ask_in(Manner("pixels"))
        for n in range(HOLD_TRIES):
            run = f"{self._run}/hold/{n}"
            pointed = await points.ask(self._plan.targets[0], self._model, run)
            pixels = await points.ask(self._plan.targets[0], in_pixels, f"{run}/pixels")
            checked = await checks.run_check(CHECKS[0], self._model, run=run)
            if not (error := pointed.error or pixels.error or checked.error):
                if all(model.takes_patterns for model in self._open):
                    return True
                error = "the model server refused the format"
        _say(f"  cannot be held to the format: {error}")
        return False

    def _first_targets(self) -> list[Target]:
        look = f"{self._plan.looks[0]}/"
        return [t for t in self._plan.targets if t.name.startswith(look)]

    async def _point_at(self, targets: Sequence[Target], manner: Manner) -> dict[str, int]:
        kind = f"point-{manner.name}"
        keep = Keeper(self._journal, kind, lambda r: bool(r["error"]))
        await points.ask_all(
            self._ask_in(manner), lambda r: keep(r.target, r), run=f"{self._run}/{kind}",
            sessions=self._plan.at_once, skip=keep.has, targets=targets,
        )  # fmt: skip
        await keep.settle(self._alive)
        names = {t.name for t in targets}
        kept = [points.PointResult(**r) for k, r in self._journal.all(kind).items() if k in names]
        return points.summary(kept)

    async def _points(self) -> None:
        await self._point_at(self._plan.targets, Manner(**self._journal.all("manner")["chosen"]))

    async def _cases(self, look: int) -> None:
        keep = Keeper(
            self._journal, "case", lambda r: bool(r["model_errors"]) or r["why"].startswith("crashed")
        )
        waiting = [c for c in self._plan.cases if not keep.has(f"{look}/{c.name}")]
        _say(f"  {len(waiting)} cases, look {look}")

        async def play() -> None:
            while waiting:
                case = waiting.pop(0)
                shown = placed(case, LOOKS[look])
                keep(
                    f"{look}/{case.name}", await try_case(shown, lambda *_: self._model, look, run=self._run)
                )

        await asyncio.gather(*(play() for _ in range(self._plan.at_once)))
        await keep.settle(self._alive)

    async def _checks(self) -> None:
        keep = Keeper(self._journal, "check", lambda r: bool(r["error"]))
        for look in self._plan.looks:
            for check in self._plan.checks:
                if not keep.has(key := f"{look}/{check.name}"):
                    keep(key, await checks.run_check(check, self._model, look, run=self._run))
        await keep.settle(self._alive)

    async def _load(self, levels: Sequence[Level]) -> None:
        for level in levels:
            if self._journal.has("level", level.name):
                continue
            talks = await asyncio.to_thread(prepare, level, self._run)
            _say(f"  {level.name}")
            result = await run_level(self._model, level, run=self._run, talks=talks)
            if result.last_errors >= IN_A_ROW or (result.errors and not await self._alive()):
                raise ServerError(f"the model server stopped answering during {level.name}")
            self._journal.add("level", level.name, asdict(result))


# ---- speech ----------------------------------------------------------------------------------------


async def hear_all(
    ear: Recogniser, clips: Sequence[Clip], folder: Path, journal: Journal, plan: Plan, alive: Alive
) -> None:
    """Everything that is measured for a recogniser."""
    for clip in clips[:2]:
        await listen(clip, folder, ear)  # not kept: it warms the server up
    keep = Keeper(journal, "clip", lambda r: bool(r["error"]))
    for chosen in rounds(clips, plan.speakers, plan.turns):
        _say(f"  {len(chosen.clips)} clips, {chosen.sessions} at once")
        await play_round(chosen, clips, folder, ear, keep, keep.has)
        await keep.settle(alive)


def _clips(one: Candidate, folder: Path, plan: Plan) -> list[Clip]:
    return [
        c
        for c in load(folder)
        if (not plan.clips or c.name in plan.clips)
        and (not one.languages or not c.lang or c.lang in one.languages)
    ]


# ---- one model, from start to end ------------------------------------------------------------------


def measure(
    one: Candidate, weights: str, folder: Path, plan: Plan, *, voices: Path | None, guard: Guard | None
) -> str:
    """Starts the model, measures it and stops it. Returns how it ended: ``done`` or why not.

    ``folder`` gets the results and the server's log.
    """
    if one.kind == "speech" and voices is None:
        raise setup.Unfit("a speech model needs the folder with the voices")
    said = {} if voices is None or one.kind != "speech" else describe(voices)
    journal = Journal(folder / f"{one.name}.jsonl", _setup(one, plan, said))
    try:
        for verdict in ("done", "unsuitable"):  # to measure it again, move its file away
            if journal.has("end", verdict):
                return str(journal.all("end")[verdict])
        end = _measure(one, weights, folder, plan, journal, voices, guard)
        journal.add("end", end.split(":")[0], end)
        return end
    finally:
        journal.close()


def _setup(one: Candidate, plan: Plan, said: Mapping[str, str]) -> dict[str, Any]:
    facts = {
        "model": one.model, "revision": one.revision, "precision": one.precision, "hardware": gpu()[0],
        "server": " ".join(one.command),
    }  # fmt: skip
    return {
        **setup.real(facts, 1, profile_of(one), plan.cases),
        "name": one.name, "kind": one.kind, "languages": list(one.languages),
        "plan": plan.described(), "test_hash": setup.test_hash(), **said,
    }  # fmt: skip


def _measure(
    one: Candidate, weights: str, folder: Path, plan: Plan, journal: Journal, voices: Path | None,
    guard: Guard | None,
) -> str:  # fmt: skip
    left = _left(guard, plan)
    if left < 30:
        return "no time: the guard ends the machine soon"
    try:
        with running(one, weights, folder / f"{one.name}.log", limit_s=left) as server:
            journal.add("server", "started", {"seconds": server.started_s, "version": server.version()})
            _say(f"{one.name}: ready after {server.started_s:.0f} s")
            limit = min(plan.minutes * 60, _left(guard, plan))
            asyncio.run(_in_time(_work(one, server, plan, journal, voices), limit))
    except TimeoutError:
        return "out of time: what was measured is kept"
    except Unsuitable as bad:
        return f"unsuitable: {bad}"
    except ServerError as bad:
        return f"server error: {bad}"
    return "done"


def _left(guard: Guard | None, plan: Plan) -> float:
    return float("inf") if guard is None else guard.left_s - plan.spare_minutes * 60


async def _in_time(work: Awaitable[None], seconds: float) -> None:
    async with asyncio.timeout(seconds):
        await work


async def _work(
    one: Candidate, server: Running, plan: Plan, journal: Journal, voices: Path | None
) -> None:  # fmt: skip
    if one.kind == "vision":
        await Vision(one.model, server.http, journal, plan, profile_of(one)).all()
    elif voices is not None:
        ear = PROTOCOLS[one.protocol](one.model, server.ws)
        await hear_all(
            ear, _clips(one, voices, plan), voices, journal, plan, health_of(server.http.removesuffix("/v1"))
        )
