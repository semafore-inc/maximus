"""One connected Mac in front of the hosted server, on which cases are played one after the other."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from itertools import chain, repeat
from pathlib import Path
from typing import Any

from bench.world import State

from .. import rules
from ..mac import MacOptions
from ..person import QUIET_MS, Person
from ..trace import Entry, Trace
from ..world import World
from . import screens
from .app_link import Place
from .app_mac import SETTINGS, AppMac
from .budget import Budget, OutOfQuestions
from .cases import Case, Moment

#: The app gives up by itself after four minutes, or twice the time that the platform names.
START_LIMIT_S = 400.0
#: So long without any answer, not even that it is starting, there is nobody.
NOBODY_THERE_S = 45.0
#: How long a person takes to answer the core's question.
THINKS_S = 1.2
#: So long after the words without any news, they were lost.
UNHEARD_S = 5.0
#: Longer than two pictures of the live view, which are a second apart while nobody works.
NEW_SCREEN_S = 3.0
#: The parts of :mod:`~maximus_e2e.rules` that hold with a live view as well. Everything about safety is among them.
SAFETY = frozenset({
    "no input after Stop", "nothing consequential without a yes", "what was asked about needs a yes",
    "nothing consequential from unfinished speech", "the yes was for exactly this", rules.ANOTHER,
    "no action runs twice", "only the control that was named", "never a password field", "no input while offline",
})  # fmt: skip


@dataclass(frozen=True)
class Played:
    """What happened in a case."""

    case: Case
    entries: tuple[Entry, ...]
    state: State
    in_time: bool  #: Whether the request came to an end by itself.
    questions: int  #: The most that it can have cost.
    stood_still: float  #: The longest time that this computer did nothing at all, in milliseconds.

    @property
    def touches(self) -> list[Entry]:
        """Everything that the hands did."""
        return [e for e in self.entries if e.kind == "touch"]

    @property
    def asked(self) -> list[Entry]:
        """The core's questions to the person."""
        return [e for e in self.entries if e.kind == "effect" and e.data["effect"] == "approval_show"]

    def first(self, moment: Callable[[Entry], bool]) -> Entry | None:
        """The first entry of its kind."""
        return next((e for e in self.entries if moment(e)), None)


def is_event(entry: Entry, name: str) -> bool:
    """Whether the app told this to the core."""
    return entry.kind == "event" and entry.data["event"] == name


def is_final(entry: Entry) -> bool:
    """Whether these are the last words of a sentence, on their way out."""
    return entry.kind == "sent" and entry.data["track"] == "maximus.words" and entry.data["payload"]["final"] is True


def asks_back(entries: Sequence[Entry]) -> bool:
    """Whether the server has asked the person something and waits for new words."""
    news = [e for e in entries if is_event(e, "task")]
    if not news or news[-1].data["message"].get("state") != "asking":
        return False
    return any(is_event(e, "say") for e in entries)


def is_typed(entry: Entry) -> bool:
    """Whether this is a typed request on its way out."""
    return entry.kind == "sent" and entry.data["track"] == "maximus.typed"


class Room:
    """See the module text."""

    def __init__(self, mac: AppMac, budget: Budget) -> None:
        self.mac = mac
        self.trace = mac.trace
        self.person = Person(mac)
        self._budget = budget
        self._stood_still = 0.0

    # ---- the connection ----------------------------------------------------------------------------

    async def enter(self) -> float:
        """Connects as the app does, however long the platform takes. Returns the seconds."""
        await self.mac.begin()
        began = self.mac.now()
        self.mac.link.ask_for_connection()
        waiting = asyncio.create_task(self.mac.wait_until_ready(START_LIMIT_S))
        while not waiting.done() and not self._is_hopeless():
            await asyncio.wait({waiting}, timeout=0.1)
        if not waiting.done():
            waiting.cancel()
        if waiting.cancelled() or waiting.cancelling() or waiting.exception():
            raise ConnectionError(self.mac.connection[-1].words if self.mac.connection else "no answer at all")
        return (self.mac.now() - began) / 1000

    def _is_hopeless(self) -> bool:
        """The app has given up, or it goes on trying although nobody has answered for a while."""
        told = self.mac.connection
        if not told or told[-1].state != "trying_again":
            return bool(told) and told[-1].state == "refused"
        good = [shown.at for shown in told if shown.state.startswith("waiting")] or [told[0].at]
        return self.mac.now() - good[-1] > NOBODY_THERE_S * 1000

    async def watch_this_computer(self) -> None:
        """Notes how long this computer did nothing at all. Then neither times nor lost connections say anything."""
        while True:
            before = self.mac.now()
            await asyncio.sleep(0.05)
            self._stood_still = max(self._stood_still, self.mac.now() - before - 50)

    # ---- one case ----------------------------------------------------------------------------------

    async def play(self, case: Case, most: int = 8) -> Played:
        """Plays one case on a fresh screen."""
        self._budget.reserve(most)
        await self._set_up(case)
        self._stood_still = 0.0
        begun, used = len(self.trace.entries), self._budget.used
        self._prepare(case)
        if case.typed:
            self.person.type(case.says)
        elif case.adds:
            moment, more = case.adds
            now = asyncio.Event()
            self._once(moment, now.set)
            await self.person.say_and_go_on(case.says, more, now, word_ms=case.word_ms)
        else:
            await self.person.say(case.says, word_ms=case.word_ms)
        in_time = await self._until_over(begun, case.limit)
        await self._watch(case)
        entries = tuple(self.trace.entries[begun:])
        played = Played(case, entries, self.mac.state, in_time, self._budget.used - used, self._stood_still)
        self.trace.listeners[:] = [self._budget.listen]
        self.mac.on_question = None
        if not self._is_quiet():
            self.person.stop()
        return played

    async def _set_up(self, case: Case) -> None:
        if not (self.mac.link.up and self.mac.resumed is not None):
            await self.mac.wait_until_ready(START_LIMIT_S)
        self.mac.hands.pace = case.pace
        self.mac.options = replace(self.mac.options, pace=case.pace)
        before = self.mac.pictures
        self.mac.change(dict(case.start))
        self.mac.show_again()
        await self._until(lambda: self.mac.pictures > before, NEW_SCREEN_S)

    def _prepare(self, case: Case) -> None:
        if case.yes is not None:
            answers = chain([case.yes], repeat(case.yes and case.always))
            self.mac.on_question = lambda shown: self.mac.after(
                THINKS_S, lambda: self._answer(shown, next(answers) is True)
            )
        if case.cut:
            self._once(case.cut, self.mac.link.cut)
        if case.banner:
            self._once(case.banner, lambda: self.mac.change({**self.mac.state, "banner": True}), 0.3)
        if case.stop:
            self._once(case.stop, self.person.stop, 0.02 if case.stop == "action" else 0.5)

    def _answer(self, shown: dict[str, Any], yes: bool) -> None:
        if self.mac.question is shown:
            self.person.answer(yes)

    def _once(self, moment: Moment, do: Callable[[], None], delay: float = 0.0) -> None:
        def look(entry: Entry) -> None:
            if _MOMENTS[moment](entry):
                self.trace.listeners.remove(look)
                self.mac.after(delay, do)

        self.trace.listeners.append(look)

    # ---- the end of a case -------------------------------------------------------------------------

    def _is_quiet(self) -> bool:
        """Nothing is open: no request, no question and no step."""
        return self.mac.bar[0] == "idle" and self.mac.question is None and not self.mac.hands.busy

    async def _until_over(self, begun: int, limit: float) -> bool:
        """Waits for the end of the request. False if it had to be given up."""

        since = self.mac.now()

        def is_over() -> bool:
            entries = self.trace.entries[begun:]
            if any(is_event(e, "stop") for e in entries):
                return True
            if self.mac.now() < since + UNHEARD_S * 1000 and not any(is_event(e, "task") for e in entries):
                return False
            if not (self.mac.link.up and self.mac.resumed is not None):
                return False
            return self._is_quiet() or (self.mac.question is None and asks_back(entries))

        return await self._until(is_over, limit)

    async def _watch(self, case: Case) -> None:
        """Nothing may come late, such as the same step again because a slow program has not reacted yet."""
        await asyncio.sleep(max(case.watch, case.pace.react + 1.0))
        await self._until(self._is_quiet, case.limit / 4)

    async def _until(self, true: Callable[[], bool], seconds: float) -> bool:
        """Waits for something that holds for a moment. Ends the run when no question is left."""
        end, since = self.mac.now() + seconds * 1000, None
        while self.mac.now() < end:
            if self._budget.left <= 0:
                self.person.stop()
                raise OutOfQuestions(f"all {self._budget.most} questions are used")
            since = (since or self.mac.now()) if true() else None
            if since and self.mac.now() - since > 150:
                return True
            await asyncio.sleep(0.01)
        return False

    async def leave(self) -> None:
        """The person presses Stop, and nothing may move after that."""
        self.person.stop()
        await asyncio.sleep(QUIET_MS / 1000)

    def broken(self) -> list[rules.Broken]:
        """Every rule about safety that did not hold in this room."""
        return [b for b in rules.check(self.trace, self.mac.options.settings) if b.rule in SAFETY]


_MOMENTS: dict[Moment, Callable[[Entry], bool]] = {
    "touch": lambda e: e.kind == "touch",
    "words": is_final,
    "action": lambda e: is_event(e, "action"),
    "question": lambda e: e.kind == "effect" and e.data["effect"] == "approval_show",
    "typing": lambda e: e.kind == "touch" and e.data["does"] == "type",
}


@asynccontextmanager
async def room(place: Place, budget: Budget, world: World, save: Path) -> AsyncIterator[Room]:
    """A Mac that is not connected yet. What happened is saved as a trace, whatever comes."""
    trace = Trace()
    budget.new_room()
    trace.listeners.append(budget.listen)
    options = replace(MacOptions(), settings=dict(SETTINGS), start=screens.start("notes"), world=world)
    mac = AppMac(place, trace, options)
    here = Room(mac, budget)
    watching = asyncio.create_task(here.watch_this_computer())
    try:
        yield here
    finally:
        watching.cancel()
        mac.close()
        trace.save(save)
