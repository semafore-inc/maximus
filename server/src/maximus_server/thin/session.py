"""One live session with the thin loop. It takes the same messages as the old ``LiveSession``.

Every input only changes what is on the desk and wakes the loop, which asks the model one question at a time.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from dataclasses import replace

from .. import messages as m
from ..joining import Part
from ..models import ActionModel
from ..runtime import Options, Publish, Runtime
from ..seeing import Frame, Frames
from . import logs
from .desk import Desk
from .ending import Reviews
from .listening import Ears
from .loop import Loop
from .minds import Minds
from .planning import Planner
from .reviewing import Reviewer
from .screen import Screen
from .telling import Teller

#: After so many seconds the device has given up a request that got no answer.
DEVICE_GIVES_UP = 15.0
GIVEN_BACK = "The person used the computer themselves and gave it back. Look at the picture again."
BACK = "The connection was lost and is back. Look at the newest picture before you do anything."


class ThinSession:
    """The thin loop behind the inputs of a session. ``reviewer`` says whether a request is finished.

    ``checker`` is what the old loop looks at its steps with. It is not used, so that both can be made alike.
    """

    def __init__(
        self, model: ActionModel, runtime: Runtime, *,
        reviewer: Reviewer | None = None, options: Options | None = None, epoch: int = 0,
        checker: object = None, minds: Minds | None = None,
    ) -> None:  # fmt: skip
        self._desk = Desk(runtime, options or Options(), epoch)
        self._teller = Teller(self._desk)
        self._reviews = Reviews(self._desk, reviewer)
        minds = minds or Minds()
        self._planner = Planner(self._desk, minds.think)
        self._loop = Loop(self._desk, self._teller, model, self._reviews, minds, self._planner)
        self._ears = Ears(
            self._desk,
            self._teller,
            stopped=self.adopt_epoch,
            ended=self._ended,
            rests=self._rest,
            judge=minds.judge,
            thinker=minds.think,
        )
        self._screen = Screen(self._desk, self._closed)
        self._tasks: set[asyncio.Task[None]] = set()
        self._cut: tuple[str, ...] = ()  # sentences whose end was lost with the connection
        self.counters = self._desk.counters

    # ---- what the server asks for ----------------------------------------------------------------

    @property
    def epoch(self) -> int:
        """Each Stop raises it."""
        return self._desk.epoch

    @property
    def runtime(self) -> Runtime:
        """What runs this session at the moment."""
        return self._desk.runtime

    @property
    def frames(self) -> Frames:
        """The pictures that are kept."""
        return self._desk.frames

    @property
    def is_open(self) -> bool:
        """Whether a request is open, or the model works for this session."""
        desk = self._desk
        thinks = self._reviews.busy or self._planner.busy or self._ears.sieve.busy
        busy = desk.request is not None or desk.working or thinks
        return busy or self._teller.asks.is_any_open(desk.now() - DEVICE_GIVES_UP)

    def takes(self, *, untargeted_type: bool) -> None:
        """What this device can do that others cannot."""
        self._desk.untargeted = untargeted_type

    def speeds(self) -> str:
        """How much was done, for the log."""
        return ", ".join(
            f"{self.counters[name]} {name}" for name in ("steps", "done", "failed", "asked_person")
        )

    def waits(self) -> str:
        """The thin loop measures nothing beyond its log lines."""
        return "see the lines of maximus.answers"

    # ---- words -----------------------------------------------------------------------------------

    def heard(self, update: m.WordUpdate) -> None:
        """Speech that the device recognised."""
        self._ears.heard(update)

    def spoken(self, part: Part) -> None:
        """Speech that a recogniser of the server heard."""
        self._ears.spoken(part)

    def sound_began(self, session_id: str, number: int, *, ago: float) -> None:
        """Somebody begins to speak."""
        self._ears.sound_began(session_id, number, ago)

    def typed(self, typed: m.Typed) -> None:
        """Text that the person typed."""
        self._ears.typed(typed)

    def instructions(self, given: m.Instructions) -> None:
        """What the person always wants."""
        self._loop.wishes(given.text)

    # ---- the screen ------------------------------------------------------------------------------

    def picture(self, frame: Frame, *, arrival: int | None = None) -> None:
        """A new picture of the screen."""
        self._screen.picture(frame, arrival)

    def controls(self, names: m.Names) -> None:
        """The controls of a picture."""
        if self._is_now(names.epoch):
            self._screen.names(names)

    def screen_info(self, info: m.ScreenInfo) -> None:
        """Which display a picture shows."""
        if self._is_now(info.epoch):
            self._screen.display(info)

    def view(self, view: m.View) -> None:
        """What the device sends pictures for."""
        if self._is_now(view.epoch):
            self._screen.view(view.view)

    def detail(self, part: m.DetailPart) -> None:
        """A sharp view of a part of the screen. This loop does not use it."""
        self.adopt_epoch(part.epoch)

    def pointer(self, point: m.Pointer) -> None:
        """Where the person points."""
        self._desk.clock.saw(point.at, self._desk.now())
        if self._is_now(point.epoch):
            self._desk.trail.add(point)

    def _is_now(self, epoch: int) -> bool:
        self.adopt_epoch(epoch)
        return epoch == self._desk.epoch

    # ---- steps -----------------------------------------------------------------------------------

    def result(self, result: m.Result) -> None:
        """How a step ended. The loop goes on with it."""
        self.adopt_epoch(result.epoch)
        request = self._desk.request
        step = request.step(result.id) if request is not None else None
        if request is None or step is None or not step.runs or result.epoch < self._desk.epoch:
            self.counters["results_ignored"] += 1
            return
        ended = replace(
            step, status=result.status, reason=result.reason or "", ended=self._desk.now(),
            result_frame=result.frame, serious=result.serious, hit=result.target,
            astray=result.no_field or result.field_unknown,
            empty=result.read is not None and result.read.changed is False and step.action.kind == "type",
        )  # fmt: skip
        self._desk.settle(ended)
        self._desk.stir()

    # ---- the person takes over -------------------------------------------------------------------

    def control(self, control: m.Control) -> None:
        """Stop, takeover, resume, clear_memory, asked, or what the device did by itself."""
        event, desk = control.event, self._desk
        if event == "stop":
            self.adopt_epoch(control.epoch)
            return
        if event == "clear_memory":
            self.adopt_epoch(control.epoch)
            self.forget()  # also with an older epoch: a Stop may have overtaken it
            return
        if not self._is_now(control.epoch):
            self.counters["control_ignored"] += 1
        elif event == "asked" and control.ask is not None:
            self._screen.asked()
            self._ears.asked(control.ask, control.source)
            self._teller.tend()
            self._teller.listening()
            desk.stir()
        elif event == "local" and control.local is not None:
            desk.by_hand = (*desk.by_hand, m.what_was_done(control.local))[-5:]
        elif event == "takeover":
            desk.paused = True
            desk.restart("takeover")
        elif event == "resume":
            desk.paused = False
            desk.look_again()
            if desk.request is not None:
                desk.request = desk.request.noted(GIVEN_BACK)
            desk.restart("resume")

    def adopt_epoch(self, epoch: int) -> None:
        """A higher epoch means that Stop was pressed, even if its own message is still on the way."""
        if epoch > self._desk.epoch:
            self.stop_acting(epoch)

    def stop_acting(self, epoch: int) -> None:
        """The person pressed Stop. The device has dropped everything already, and so do we."""
        self._desk.epoch = max(self._desk.epoch, epoch)
        self._ears.stop()
        self._closed()
        self._desk.paused = False
        self._screen.confirm()  # with the new epoch

    def _rest(self) -> None:
        """Nobody needs what is being thought about beside the work."""
        self._reviews.cancel()
        self._planner.cancel()

    def _closed(self) -> None:
        """The device closed the request itself, so it expects no word about it. Its goal is kept."""
        self._rest()
        self._desk.lose_results()
        if self._desk.request is not None:
            logs.ended("stopped", self._desk.request)
        self._desk.keep_goal()
        self._desk.request = None
        self._ears.close()
        self._teller.forget()
        self._desk.restart("stopped")

    def _ended(self, how: str) -> None:
        """The words end the request: it is not wanted any more, or it is too much."""
        self._rest()
        self._desk.lose_results()
        request, desk = self._desk.request, self._desk
        if request is None:
            return
        logs.ended(how, request)
        if how != "settled":
            desk.keep_goal()
        if how in ("failed", "settled"):
            self._teller.end("failed" if how == "failed" else "done")
        else:
            self._teller.drop()
        self._ears.close()
        desk.restart(how)

    def stop_talking(self) -> None:
        """Ends spoken output only. There is none."""
        self.counters["stop_talking"] += 1

    def forget(self) -> None:
        """Forgets every word, picture and step, and ends the request."""
        desk = self._desk
        self._rest()
        self._teller.drop()
        self._teller.forget_end()
        self._ears.forget()
        self._loop.forget()
        desk.goals, desk.past, desk.blocks, desk.doubts, desk.by_hand = (), (), (), {}, ()
        desk.talk = ()
        desk.frames.clear()
        desk.trail.clear()
        desk.look_again()
        desk.paused = False
        desk.restart("forget")

    # ---- the connection --------------------------------------------------------------------------

    def disconnected(self) -> None:
        """The connection is gone. Nothing runs until the device is back."""
        desk = self._desk
        self._rest()
        self._ears.sieve.release()
        self._cut = (*self._cut, *self._ears.cut())
        self._screen.leave()
        self._teller.rest()
        self._loop.forget()
        desk.connected, desk.working, desk.turn = False, False, desk.turn + 1
        for task in self._tasks:
            task.cancel()

    def reconnected(self, runtime: Runtime, hello: m.Hello) -> None:
        """The device is back on a new connection. What has no result may have run or not."""
        desk = self._desk
        desk.runtime, desk.connected, desk.paused = runtime, True, False
        desk.clock.forget()
        desk.look_again()
        cut, self._cut = self._cut, ()
        if hello.epoch > desk.epoch:
            self.stop_acting(hello.epoch)
            return
        self._desk.lose_results()
        if desk.request is not None:
            desk.request = desk.request.noted(BACK)
        self._teller.back()
        self._ears.lose(cut)
        desk.restart("back")

    # ---- work ------------------------------------------------------------------------------------

    async def work(self, turn: int, publish: Publish) -> None:
        """Works on the request, until it is over or the person's turn."""
        await self._kept(self._loop.run(turn, publish))

    async def check(self, turn: int, publish: Publish) -> None:
        """A review beside the work. It never sends a step, and it never ends the request."""
        if turn != self._desk.turn:
            return
        self._desk.works_for(None)
        review = await self._reviews.judge(says_done=False)
        if review is not None:
            self._loop.advise(review)

    async def tidy(self) -> None:
        """There is nothing to tidy: every question stands alone."""

    async def _kept(self, work: Coroutine[None, None, None]) -> None:
        """Runs the work so that a lost connection can end it."""
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            await work
        finally:
            if task is not None:
                self._tasks.discard(task)
