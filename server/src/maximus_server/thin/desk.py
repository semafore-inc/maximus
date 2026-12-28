"""What the parts of the thin loop share: the request, the pictures, and a way to wait for news."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import replace

from .. import messages as m
from ..controls import Control
from ..prompt import quoted
from ..runtime import Options, Runtime
from ..seeing import DeviceClock, Frame, Frames, PointerTrail
from . import logs
from .guarding import Block, block_after, moved, remembered
from .past import Past, with_one_more
from .request import Goal, Request, Step

#: What was forbidden in a task holds as long as the task is kept. So it is more than anybody goes back to.
KEEP_GOALS = 12
#: So many of them are offered to go back to.
KEEP_LEFT = 6
#: So much of the talk is told when it has to be clear what new words mean.
KEEP_TALK, MAX_TALK = 6, 200
#: The turn that the work of this asyncio task was started for. ``None`` for everything else.
_TURN: ContextVar[int | None] = ContextVar("the turn of the work", default=None)


class Over(Exception):
    """The work ends here. What the person is told about it was sent already."""


class Desk:
    """The state of one session. What is on it does not change, it is only replaced."""

    def __init__(self, runtime: Runtime, options: Options, epoch: int) -> None:
        self.runtime, self.options, self.epoch = runtime, options, epoch
        self.request: Request | None = None
        self.goals: tuple[Goal, ...] = ()  #: Requests that did not get to their end, the oldest first.
        self.past: tuple[Past, ...] = ()  #: The last requests, finished or not, for the model to know.
        self.unproven: frozenset[str] = frozenset()  #: Sentences of the request that may be for others.
        self.overhears: frozenset[str] = frozenset()  #: The same, but not in the request yet.
        self.overheard: tuple[str, ...] = ()  #: What was said last and was not for us.
        self.talk: tuple[str, ...] = ()  #: What the person and we said last.
        self.blocks: tuple[Block, ...] = ()
        self.doubts: dict[
            str, str
        ] = {}  #: Questions about a step that nobody asked for, and what each is about.
        self.by_hand: tuple[str, ...] = ()  #: What the device did by itself since the last request.
        self.counters: Counter[str] = Counter()
        self.frames, self.trail, self.clock = Frames(), PointerTrail(), DeviceClock()
        self.ids = m.Ids()
        self.paused = False  #: The person uses the computer.
        self.off = False  #: The screen is not shown.
        self.connected = True
        self.needs_after = 0  #: Only a picture that arrived later than this one counts.
        self.last_words = 0.0
        self.untargeted = False  #: Whether the device takes a text without a field.
        self.turn = 0
        self.working = False
        self._bell = asyncio.Event()

    def now(self) -> float:
        """The time on the loop's clock."""
        return asyncio.get_running_loop().time()

    # ---- pictures --------------------------------------------------------------------------------

    @property
    def picture(self) -> Frame | None:
        """The newest picture, if it shows the screen as it is now."""
        return self.frames.latest if self.frames.seen > self.needs_after else None

    def controls(self, frame: Frame | None) -> tuple[Control, ...]:
        """The controls of a picture, as far as they are known."""
        return (self.frames.names(frame.number) or ()) if frame is not None else ()

    def look_again(self) -> None:
        """What came so far does not show the screen any more."""
        self.needs_after = self.frames.arrivals

    # ---- waiting ---------------------------------------------------------------------------------

    def stir(self) -> None:
        """Something has happened. Everybody who waits looks again."""
        bell, self._bell = self._bell, asyncio.Event()
        bell.set()

    async def until(self, done: Callable[[], bool], limit: float | None = None) -> bool:
        """Waits until this is true, but no longer than ``limit`` seconds. Says whether it is.

        Not with ``asyncio.wait_for``: before Python 3.12 it loses a cancellation that comes together with
        the news. Then the old work goes on beside the new, and does everything twice.
        """
        end = None if limit is None else self.now() + limit
        while not done():
            self._goes_on()
            left = None if end is None else end - self.now()
            if left is not None and left <= 0:
                return False
            try:
                async with asyncio.timeout(left):
                    await self._bell.wait()
            except TimeoutError:
                self._goes_on()
                return done()
        self._goes_on()
        return True

    # ---- work ------------------------------------------------------------------------------------

    def works_for(self, turn: int | None) -> None:
        """This asyncio task is the work of this turn. With ``None``, it is no such work."""
        _TURN.set(turn)

    @property
    def own_turn(self) -> int | None:
        """The turn that this asyncio task works for, if it is such work."""
        return _TURN.get()

    @property
    def is_overtaken(self) -> bool:
        """Whether this is work for an earlier turn. The runtime cancels it, but only a moment later."""
        return self.own_turn not in (None, self.turn)

    def _goes_on(self) -> None:
        if self.is_overtaken:
            raise Over

    @property
    def may_work(self) -> bool:
        """Whether there is something to do, and nobody else's turn."""
        request = self.request
        return request is not None and request.state != "asking" and not self.paused and self.connected

    def start(self) -> None:
        """Begins the work, unless it goes on already."""
        self.stir()
        if self.may_work and not self.working:
            self.working = True
            self.runtime.start_work(self.turn)

    def restart(self, why: str) -> None:
        """Stops the work here and now, and begins it anew if there is still something to do."""
        self.turn, self.working = self.turn + 1, False
        request = self.request
        self.runtime.replace_intent(
            {
                "epoch": self.epoch,
                "task": request.id if request else None, "rev": request.rev if request else 0,
                "turn": self.turn, "why": why,
            }
        )  # fmt: skip
        self.start()

    @property
    def allowed(self) -> frozenset[str]:
        """The doubts that the person has answered with a yes."""
        said = self.request.sentences if self.request is not None else ()
        return frozenset(self.doubts[one.about] for one in said if one.is_yes and one.about in self.doubts)

    def settle(self, step: Step) -> None:
        """Keeps the result of a step, and what must not come again because of it."""
        if self.request is None:
            return
        logs.stepped(step, self.last_words)
        if (block := block_after(step, self.request)) is not None:
            self.blocks = remembered(self.blocks, block)
        self.request = self.request.puts(step)

    def lose_results(self) -> None:
        """Nobody will hear how the steps ended that are still out. Each of them may have run."""
        for step in self.request.running if self.request is not None else ():
            self.settle(replace(step, status="unknown", ended=self.now()))

    def talked(self, who: str, text: str) -> None:
        """Somebody said this, and it was no talk of others."""
        line = f"{who}: {quoted(text[-MAX_TALK:])}"
        if line not in self.talk[-1:]:
            self.talk = (*self.talk, line)[-KEEP_TALK:]

    @property
    def left(self) -> tuple[Goal, ...]:
        """The tasks that the person may want to go back to, the oldest first."""
        return tuple(one for one in self.goals if not one.dropped)[-KEEP_LEFT:]

    def leaves(self, request: Request, *, aside: bool) -> None:
        """The person has moved on from this task. The device goes on under its id, so it gets another one."""
        name = self.ids.task()
        goal = Goal(name, request.sentences, request.steps, request.kept, request.goal, aside)
        self.goals = (*self.goals, goal)[-KEEP_GOALS:]
        self.blocks = moved(self.blocks, request.id, name)
        self.remember(replace(request, id=name), finished=False)

    def takes_up(self, goal: Goal, into: str) -> None:
        """The person goes back to a task. It is part of this request now."""
        self.goals = tuple(one for one in self.goals if one.id != goal.id)
        self.past = tuple(one for one in self.past if one.id != goal.id)
        self.blocks = moved(self.blocks, goal.id, into)

    def keep_goal(self) -> None:
        """The request ends before it is finished. "Continue" goes on with it."""
        self.lose_results()
        request = self.request
        if request is not None and request.sentences:
            goal = Goal(request.id, request.sentences, request.steps, request.kept, request.goal)
            self.goals = (*self.goals, goal)[-KEEP_GOALS:]
            self.remember(request, finished=False)

    def remember(self, request: Request, *, finished: bool, told: str = "") -> None:
        """What was asked and what came of it stays known, for "that sheet" or "the same for June"."""
        self.past = with_one_more(self.past, request, finished=finished, told=told)
