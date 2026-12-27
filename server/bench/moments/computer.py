"""The made-up computer: it carries out steps one after the other, and sends pictures as the Mac app does."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from maximus_server import messages as m
from maximus_server.harmless import only_moves_around
from maximus_server.lines import parse_line
from maximus_server.seeing import Area, Frame
from maximus_server.session import LiveSession

from .conditions import Conditions, Draws, Spread
from .requests import Request, Step

LONGEST_HOLD_S = 4.0  #: New voices hold one step for so long at most (the core's ``LONGEST_HOLD_MS``).
CLOCK = (960, 0, 30, 10)  #: Where a clock stands in the menu bar.
APART_S = 1e-6  #: Two timers for the same moment may run in any order.


@dataclass(frozen=True)
class Look:
    """What a picture shows."""

    steps: int = 0  #: How many of the right steps.
    whole: bool = True  #: Not only half of what the last one leads to.
    others: int = 0  #: How many steps that were not right, or were taken back.
    ticks: int = 0


@dataclass
class Computer:
    """Times are on the loop's clock, in seconds."""

    request: Request
    conditions: Conditions
    draws: Draws
    session: LiveSession | None = None
    taken_back: float = float("inf")  #: When the person had said that the first request was wrong.
    right: int = 0
    early: int = 0  #: Whether the step that was taken back had run before that.
    late: int = 0  #: Whether it ran only after the person had taken it back.
    unwanted: int = 0  #: Steps that nobody had asked for, or that were done already.
    acted: list[float] = field(default_factory=list)  #: When each right step was done.
    all_acted: list[float] = field(default_factory=list)
    ready: dict[int, float] = field(default_factory=dict)  #: When the screen showed all of so many steps.
    looks: dict[int, Look] = field(default_factory=dict)  #: By the number of the picture.
    after: dict[str, int] = field(default_factory=dict)  #: How far the request was after a step.
    dropped_at: list[float] = field(default_factory=list)  #: When the server had the device drop its steps.
    ended: str = ""
    news: asyncio.Event = field(default_factory=asyncio.Event)
    speaking: bool = False
    _look: Look = field(default_factory=Look)
    _changes: tuple[Area, ...] = ()
    _place: tuple[int, int, int, int] = (0, 0, 1000, 1000)
    _queue: tuple[dict[str, Any], ...] = ()
    _rev: int = 0
    _busy: bool = False
    _came: dict[str, float] = field(default_factory=dict)  #: When each step came.
    #: When each voice began, by the number of its words. Without those for somebody else.
    _voices: dict[int, float] = field(default_factory=dict)
    _held: dict[str, float] = field(default_factory=dict)  #: Since when a voice holds a step.
    _over: dict[int, float] = field(default_factory=dict)  #: When the person had said each of their words.
    _until: float = 0.0  #: The first step waits until then, because its sentence may go on.
    _timer: asyncio.TimerHandle | None = None  #: When to look at the first step again.
    _doing: asyncio.TimerHandle | None = None  #: The end of what the device does with the first step now.
    _due: asyncio.TimerHandle | None = None
    _sent: float = float("-inf")
    _up: float = 0.0  #: Nothing overtakes on the way to the server, and nothing on the way back.
    _down: float = 0.0

    @property
    def over(self) -> bool:
        """Whether the server has ended the request."""
        return bool(self.ended)

    # ---- the connection ------------------------------------------------------------------------

    def tell(self, what: Callable[[LiveSession], None]) -> None:
        """Sends something to the server."""
        loop = asyncio.get_running_loop()
        self._up = max(self._up + APART_S, loop.time() + self.draws.time("up", self.conditions.link))
        loop.call_at(self._up, self._arrive, what)

    def _arrive(self, what: Callable[[LiveSession], None]) -> None:
        if self.session is not None:
            what(self.session)

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        """The server sends something."""
        loop = asyncio.get_running_loop()
        self._down = max(self._down + APART_S, loop.time() + self.draws.time("down", self.conditions.link))
        loop.call_at(self._down, self._take, topic, data)

    def _take(self, topic: str, data: dict[str, Any]) -> None:
        if topic == m.TASK:
            state = data["state"]
            if state == "ignored":
                self._voices.pop(data["ask"], None)
                self.ended = self.ended if self._voices else state  # nothing else to do if nobody else spoke
            else:
                self.ended = state if state in ("done", "failed", "asking") else ""
            if data["rev"] > self._rev or self.ended:
                self._rev = max(self._rev, data["rev"])
                self._drop()
            self._next()
        elif topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            self._queue = (*self._queue, data)
            self._came[data["id"]] = _now()
            self._next()
        self.news.set()

    def _drop(self) -> None:
        self.dropped_at.append(asyncio.get_running_loop().time())
        waiting, self._queue, self._until = self._queue, (), 0.0
        if self._doing is not None:
            self._doing.cancel()
        self._doing, self._busy = None, False
        for data in waiting:
            self._answer(data, "cancelled")

    def _answer(self, data: dict[str, Any], status: str) -> None:
        shown = max(self.looks, default=0)
        self.tell(lambda session: session.result(m.Result(session.epoch, data["id"], status, shown)))

    # ---- the steps -----------------------------------------------------------------------------

    def _next(self) -> None:
        """Reads the control of the first step, once nothing holds that (the core's ``check_first``)."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._busy or not self._queue:
            return
        loop, data = asyncio.get_running_loop(), self._queue[0]
        until = max(self._until, self._voice_holds(data))
        if until > loop.time():
            self._timer = loop.call_at(until, self._next)
            return
        self._busy = True
        self._doing = loop.call_later(self._time("act", data, self.conditions.act), self._decide, data)

    def _decide(self, data: dict[str, Any]) -> None:
        """The control is known. What holds the step now has it read again (the core's ``decide``)."""
        self._busy, now = False, _now()
        if self._voice_holds(data) <= now:
            known = next((parse_line(s.line).action for s in self._all() if _is(data, s.line)), None)
            is_harmless = known is not None and only_moves_around(known)
            since = self._came[data["id"]]
            if data["from_partial"] and not is_harmless and data["ask"] in self._over:
                if self._over[data["ask"]] > now:
                    self._wait_for_the_end(data, since + self.conditions.sentence)
                    return
                since = max(since, self._over[data["ask"]])
            is_clear = data.get("clause_clear", False) and is_harmless
            until = since + self.conditions.hold
            if is_clear or not (data["from_partial"] or self.speaking) or until <= now:
                self._busy = True
                travel = self.conditions.travel if data.get("x") is not None else 0.0
                self._doing = asyncio.get_running_loop().call_later(travel, self._do, data)
                return
            self._until = until
        self._next()

    def _wait_for_the_end(self, data: dict[str, Any], until: float) -> None:
        """The person still says what this step came from. If that takes too long, it goes back."""
        if until > _now():
            self._until = until
            self._next()
            return
        others, self._queue, self._until = self._queue[1:], (), 0.0
        self._answer(data, "stale")
        for other in others:
            self._answer(other, "cancelled")

    def _voice_holds(self, data: dict[str, Any]) -> float:
        """Until when it waits because of a newer voice. A step for those words shows that they were heard."""
        newest = max(self._voices, default=0)
        if not self.conditions.voice_hold or any(one["ask"] >= newest for one in (data, *self._queue)):
            return 0.0
        until = self._voices[newest] + self.conditions.voice_hold
        if until <= _now():
            return 0.0
        return min(until, self._held.setdefault(data["id"], _now()) + LONGEST_HOLD_S)

    def hears_voice(self, number: int) -> None:
        """The person begins to say something new."""
        self.hears_silence()
        self.speaking = True
        self._voices[number], self._over[number] = _now(), float("inf")

    def hears_silence(self) -> None:
        """The person has finished what they were saying."""
        self.speaking, words = False, max(self._over, default=0)
        if self._over.get(words) == float("inf"):
            self._over[words], self._until = _now(), 0.0
            self._next()

    def _all(self) -> tuple[Step, ...]:
        wrong = (self.request.wrong,) if self.request.wrong is not None else ()
        return (*self.request.steps, *wrong)

    def _do(self, data: dict[str, Any]) -> None:
        self._busy, self._until = False, 0.0
        self._queue = self._queue[1:]
        self._act(data)
        self._next()

    def _time(self, kind: str, data: dict[str, Any], spread: Spread) -> float:
        """The same step takes as long in every run, however many others a server sends."""
        return self.draws.time(f"{kind} {data['kind']} {data.get('x')} {data.get('y')}", spread)

    def _act(self, data: dict[str, Any]) -> None:
        now, steps, wrong = asyncio.get_running_loop().time(), self.request.steps, self.request.wrong
        self.all_acted.append(now)
        if self.right < len(steps) and _is(data, steps[self.right].line):
            self.right += 1
            self.acted.append(now)
        elif wrong is not None and _is(data, wrong.line) and not (self.early or self.late or self.right):
            late = now >= self.taken_back
            self.early, self.late = int(not late), int(late)
        else:
            self.unwanted += 1
        self.after[m.Ids.short(data["id"])] = self.right
        self._answer(data, "done")
        self._show_effect(data)
        self.news.set()

    # ---- the screen ----------------------------------------------------------------------------

    def _show_effect(self, data: dict[str, Any]) -> None:
        loop, times = asyncio.get_running_loop(), self.conditions
        place = (max(0, (data.get("x") or 500) - 60), max(0, (data.get("y") or 500) - 20), 300, 200)
        others, after = self.early + self.late + self.unwanted, self._time("effect", data, times.effect)
        whole = Look(self.right, True, others)
        if times.settle is not None:
            loop.call_later(after, self._change, Look(self.right, False, others), place)
            after += self._time("settle", data, times.settle)
        loop.call_later(after, self._change, whole, place)

    def _change(self, look: Look, place: tuple[int, int, int, int]) -> None:
        if (look.steps, look.others) < (self._look.steps, self._look.others):
            return  # a later step has changed the screen already
        self._look = Look(look.steps, look.whole, look.others, self._look.ticks)
        if look.whole:
            self.ready.setdefault(look.steps, asyncio.get_running_loop().time())
        self._picture(place)

    def begin(self) -> None:
        """The screen as it is before anything is said."""
        self.ready[0] = asyncio.get_running_loop().time()
        self._picture((0, 0, 1000, 1000))

    async def tick(self, every: float) -> None:
        """Something else moves all the time."""
        while True:
            await asyncio.sleep(every)
            look = self._look
            self._look = Look(look.steps, look.whole, look.others, look.ticks + 1)
            self._picture(CLOCK)

    def _picture(self, place: tuple[int, int, int, int]) -> None:
        """Sends a picture now, or as soon as the next one may go. The newest one wins."""
        loop = asyncio.get_running_loop()
        self._changes = (*self._changes[-30:], Area(*place, len(self.looks) + 1))
        if self._due is None:
            self._due = loop.call_at(max(loop.time(), self._sent + self.conditions.pictures), self._send)

    def _send(self) -> None:
        now, number = asyncio.get_running_loop().time(), len(self.looks) + 1
        self._due, self._sent, self.looks[number] = None, now, self._look
        data = repr(self._look).encode()
        frame = Frame(number, int(now * 1000), 1, "image/png", data, self._changes)
        self.tell(lambda session: session.picture(frame))


def _now() -> float:
    """The time of the made-up clock."""
    return asyncio.get_running_loop().time()


def _is(data: dict[str, Any], line: str) -> bool:
    action = parse_line(line).action
    return action is not None and (data["kind"], data.get("x"), data.get("y")) == (
        action.kind,
        action.x,
        action.y,
    )
