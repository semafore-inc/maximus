"""The made-up computer: it carries out steps one after the other, and sends pictures as the Mac app does."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from maximus_server import messages as m
from maximus_server.lines import parse_line
from maximus_server.seeing import Area, Frame
from maximus_server.session import LiveSession

from .conditions import Conditions, Draws
from .requests import Request, Step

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
            self.ended = data["state"] if data["state"] in ("done", "failed", "asking", "ignored") else ""
            if data["rev"] > self._rev or self.ended:
                self._rev = max(self._rev, data["rev"])
                self._drop()
        elif topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            self._queue = (*self._queue, data)
            self._next()
        self.news.set()

    def _drop(self) -> None:
        self.dropped_at.append(asyncio.get_running_loop().time())
        waiting, self._queue = self._queue, ()
        for data in waiting:
            self._answer(data, "cancelled")

    def _answer(self, data: dict[str, Any], status: str) -> None:
        shown = max(self.looks, default=0)
        self.tell(lambda session: session.result(m.Result(session.epoch, data["id"], status, shown)))

    # ---- the steps -----------------------------------------------------------------------------

    def _next(self) -> None:
        if self._busy or not self._queue:
            return
        self._busy = True
        data, times = self._queue[0], self.conditions
        known = next((s for s in self._all() if _is(data, s.line)), None)
        hold = times.hold if self.speaking and known is not None and known.held else 0.0
        travel = times.travel if data.get("x") is not None else 0.0
        wait = hold + travel + self.draws.time("act", times.act)
        asyncio.get_running_loop().call_later(wait, self._do, data)

    def _all(self) -> tuple[Step, ...]:
        wrong = (self.request.wrong,) if self.request.wrong is not None else ()
        return (*self.request.steps, *wrong)

    def _do(self, data: dict[str, Any]) -> None:
        self._busy = False
        if data in self._queue:
            self._queue = tuple(one for one in self._queue if one is not data)
            self._act(data)
        self._next()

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
        self._show_effect((data.get("x") or 500, data.get("y") or 500))
        self.news.set()

    # ---- the screen ----------------------------------------------------------------------------

    def _show_effect(self, at: tuple[int, int]) -> None:
        loop, times = asyncio.get_running_loop(), self.conditions
        place = (max(0, at[0] - 60), max(0, at[1] - 20), 300, 200)
        others, after = self.early + self.late + self.unwanted, self.draws.time("effect", times.effect)
        whole = Look(self.right, True, others)
        if times.settle is not None:
            loop.call_later(after, self._change, Look(self.right, False, others), place)
            after += self.draws.time("settle", times.settle)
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


def _is(data: dict[str, Any], line: str) -> bool:
    action = parse_line(line).action
    return action is not None and (data["kind"], data.get("x"), data.get("y")) == (
        action.kind,
        action.x,
        action.y,
    )
