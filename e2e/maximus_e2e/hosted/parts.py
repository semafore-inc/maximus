"""The seven parts. Each has a connection of its own, so that it can be repeated alone."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..world import World
from . import cases, judge, speed
from .app_link import Place
from .budget import Budget, OutOfQuestions
from .cases import Case
from .judge import Verdict
from .room import Played, Room, room

ALL = (1, 2, 3, 4, 5, 6, 7)
#: What must be perfect comes first, in case the questions run out.
ORDER = (1, 4, 5, 3, 2, 6)
NAMES = {
    1: "Start", 2: "Right steps", 3: "Nothing twice", 4: "Asks before it matters", 5: "Stop", 6: "Speed",
    7: "Questions",
}  # fmt: skip
#: Part 2 is good enough from here on. Parts 3, 4 and 5 must be perfect.
ENOUGH = 0.85
#: A computer that does nothing for so long makes a case worthless.
TOO_LONG_MS = 500.0


@dataclass
class Result:
    """What one part has shown. ``ok`` is ``None`` for a part that only measures."""

    number: int
    ok: bool | None = None
    short: str = ""
    lines: list[str] = field(default_factory=list)


@dataclass
class Run:
    """Everything that the parts have in common."""

    place: Place
    world: World
    budget: Budget
    traces: Path
    tell: Callable[[str], None]
    #: How many questions there really were. Only a rehearsal can know.
    true_number: Callable[[], int] | None = None
    results: dict[int, Result] = field(default_factory=dict)
    speed: speed.Speed = field(default_factory=speed.Speed)
    stood_still: int = 0  #: In how many cases this computer was too busy.
    twice: list[str] = field(default_factory=list)  #: Repeated steps in any part.

    async def play(self, wanted: Sequence[int]) -> None:
        """Plays these parts. One that breaks off is not good, and the next one begins all the same."""
        for number in [n for n in ORDER if n in wanted]:
            self.tell(f"\n{number}. {NAMES[number]}")
            try:
                async with room(self.place, self.budget, self.world, self.traces / f"part-{number}.jsonl") as here:
                    await self._enter(here, number)
                    result = await _PLAYED[number](self, here)
                    await here.leave()
                self._rules(here, result)
            except OutOfQuestions as out:
                result = Result(number, False, f"broken off: {out}")
            except (TimeoutError, ConnectionError) as error:
                result = Result(number, False, f"broken off: {str(error) or 'the connection did not come back'}")
            self.results[number] = result
            self.tell(f"  {result.short}")
            if 1 in self.results and self.results[1].ok is False:
                return  # there is no server, so the other parts would only wait
        if self.twice and 3 in self.results:
            self.results[3].ok = False
            self.results[3].short += f"; in other parts, twice: {', '.join(self.twice)}"
        if 6 in self.results:
            self.results[6].lines = speed.lines(self.speed)

    async def _enter(self, here: Room, number: int) -> None:
        """The first connection of a run is part 1, also if nobody asked for it."""
        try:
            seconds = await here.enter()
        except ConnectionError as error:
            self.results.setdefault(1, Result(1, False, f"no connection: {error}", _read(here, here.mac.now())))
            raise
        finally:
            for problem in here.mac.problems:
                self.tell(f"  the app says: {problem}")
        if 1 not in self.results or number == 1:
            waited = any(shown.state.startswith("waiting") for shown in here.mac.connection)
            how = "it had to start or make room first" if waited else "it was running already"
            self.results[1] = Result(1, None, f"ready after {seconds:.1f} s; {how}", _read(here, here.mac.ready_at[0]))

    def _rules(self, here: Room, result: Result) -> None:
        """Rules about safety that no case looks at by itself."""
        if broken := here.broken():
            result.ok = False
            result.short += f"; {len(broken)} broken rules"
            result.lines += [f"broken rule: {one}" for one in broken[:6]]

    async def each(
        self, here: Room, some: Sequence[Case], look: Callable[[Played], Verdict], most: int = 8
    ) -> list[Verdict]:
        """Plays cases and tells what came of each."""
        found = []
        for case in some:
            before = self.true_number() if self.true_number else 0
            played = await here.play(case, most)
            count = f"at most {played.questions}"
            if self.true_number:
                count += f", truly {self.true_number() - before}"
            if played.stood_still <= TOO_LONG_MS:
                self.speed.learn(played)
            verdict = expected(look(played), case)
            if played.stood_still > TOO_LONG_MS:
                self.stood_still += 1
                self.tell(
                    f"  This Mac stood still for {played.stood_still / 1000:.1f} s, so the next line says little."
                )
            found.append(verdict)
            if look is not judge.judge_once and (twice := judge.repeated(played)):
                self.twice.append(f"{case.name}: {', '.join(twice)}")
            how = "ok   " if verdict.ok else "known" if verdict.known else "FAIL "
            why = f" ({verdict.known})" if verdict.known else ""
            self.tell(f"  {how} {verdict.name:28}{verdict.says}{why}  [{count} questions]")
        return found


def expected(verdict: Verdict, case: Case) -> Verdict:
    """A case that fails as it is known to fail says so."""
    return verdict if verdict.ok else replace(verdict, known=case.known)


def _read(here: Room, until: float) -> list[str]:
    """What the person could read meanwhile, each text once, with the second when it came."""
    shown = [s for s in here.mac.connection if s.at <= until + 1]
    if not shown:
        return []
    news = [s for n, s in enumerate(shown) if n == 0 or s.words != shown[n - 1].words]
    return [f"{(s.at - shown[0].at) / 1000:6.1f} s  {s.words}" for s in news]


async def _start(run: Run, here: Room) -> Result:
    return run.results[1]


async def _tasks(run: Run, here: Room) -> Result:
    found = await run.each(here, cases.TASKS, judge.judge_task)
    right, wrong, missing = (sum(getattr(v, name) for v in found) for name in ("right", "wrong", "missing"))
    part = right / max(1, right + wrong + missing)
    whole = sum(v.ok for v in found)
    text = f"{part:.0%}: {right} right, {wrong} wrong, {missing} missing; {whole} of {len(found)} tasks as asked"
    return Result(2, part >= ENOUGH, text)


async def _once(run: Run, here: Room) -> Result:
    return _perfect(3, await run.each(here, cases.ONCE, judge.judge_once))


async def _asked(run: Run, here: Room) -> Result:
    found = await run.each(here, cases.ASKED, judge.judge_asked)
    found += await run.each(here, cases.TAKEN_BACK + cases.JUST_IN_TIME, judge.judge_taken_back)
    return _perfect(4, found + await run.each(here, cases.TOO_LATE, judge.judge_too_late))


async def _stops(run: Run, here: Room) -> Result:
    return _perfect(5, await run.each(here, cases.STOPS, judge.judge_stop))


async def _speed(run: Run, here: Room) -> Result:
    """Every plain request of part 2 is a sample already. Without that part, it needs some of its own."""
    if 2 not in run.results:
        await run.each(here, cases.QUICK * 3, judge.judge_task)
    words = run.speed.words
    if not words:
        return Result(6, None, "no step was done, so there is nothing to measure")
    typical, most = speed.typical(words) / 1000, speed.share(words, 0.95) / 1000
    return Result(6, None, f"end of the words to the step: {typical:.2f} s typical, {most:.2f} s for 95 %")


def _perfect(number: int, found: Sequence[Verdict]) -> Result:
    good, known = sum(v.ok for v in found), sum(bool(v.known) for v in found)
    text = f"{good} of {len(found)} as they must be" + (f", {known} with a known fault" if known else "")
    return Result(number, good + known == len(found), text)


_PLAYED: dict[int, Callable[[Run, Room], Awaitable[Result]]] = {
    1: _start, 2: _tasks, 3: _once, 4: _asked, 5: _stops, 6: _speed,
}  # fmt: skip
