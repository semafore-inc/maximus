"""How the steps ended that the device was sent, and what follows if it never says."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from . import messages as m
from .runtime import Publish
from .seeing import Frame
from .tasks import Step
from .work import Worker

#: The device says so only of a step that did nothing.
DID_NOTHING = frozenset({"cancelled", "stale", "refused", "denied"})


class Results(Worker):
    """Takes in results. :class:`~maximus_server.listener.Listener` adds the words."""

    _late_timer: asyncio.TimerHandle | None = None
    _resumed: float = -1.0  #: When the person last let us go on.
    _changed = 0.0  #: When the request last changed.
    _last_result = 0.0  #: Steps run one after the other, so the time of each starts again with this.

    def result(self, result: m.Result) -> None:
        """How an action ended."""
        step = self.steps.get(result.id) or self._past.get(result.id)
        if result.epoch < self.epoch or step is None or not (step.status == "sent" or step.assumed):
            self.counters["result_ignored"] += 1
            return
        over = self.task is None or step.task != self.task.id
        if over and result.status == "denied":  # the person's "no" counts all the same
            self._gate.refuse(step.action, during=self._open, by_person=True, old=1)
        ended = step.ends(result.status, self.frames.arrivals, self._now(), after=result.frame)
        if step.id in self._past:
            self._past = {name: past for name, past in self._past.items() if name != step.id}
            return
        self._last_result = self._now()
        self._take_in(ended, result.reason)
        self._expect_results()

    def _take_in(self, step: Step, reason: str | None = None) -> None:
        """Notes how a step ended, and goes on from there."""
        self.steps[step.id] = step
        self._gate.doubtful = {k: v for k, v in self._gate.doubtful.items() if k != step.id}
        self.log.add("result", step.task, step.rev, step=step.short, status=step.status)
        if self.task is None or step.task != self.task.id:
            return
        if step.action.draws and step.status == "done":
            return
        older = step.rev != self.task.rev
        if not older or step.status not in ("cancelled", "stale"):
            self._note_result(step, reason)
            self._go_on = True
        if not older:
            self._count_setback(step.status)
        elif step.status not in DID_NOTHING:
            self._plan_again()
        if step.status == "unknown" and self._turn is not None:
            self._replace_work("step_unknown")  # this answer was planned without knowing that
        if older:
            self._release()  # steps wait for this one, see :meth:`_older_runs`
        self._maybe_check()
        self._poke()

    def _plan_again(self) -> None:
        """A step from before the change ran after all. What waits for it was planned without knowing."""
        if not self._gate.queue:
            return
        self._drop_queue("an earlier step had still run")
        if self._turn is not None:
            self._replace_work("older_step_ran")

    def _count_setback(self, status: str) -> None:
        """Stops a plan whose step did not work, and gives up when nothing works."""
        if self.task is None or status == "cancelled":
            return
        self.task = replace(self.task, setbacks=0 if status == "done" else self.task.setbacks + 1)
        if status == "done":
            return
        self._gate.queue = []
        if self.task.setbacks >= self.options.max_setbacks:
            self._give_up("It did not work. Please have a look.", self.runtime.publish)
        if self._turn is not None and self._turn.inputs:
            self._replace_work("step_failed")

    # ---- results that do not come --------------------------------------------------------------

    def _change(self, title: str, *, kind: str = "changed") -> None:
        self._changed = self._now()
        super()._change(title, kind=kind)
        self._expect_results()

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        super()._send(action, frame, publish)
        self._expect_results()

    def _stop_timers(self) -> None:
        super()._stop_timers()
        self._expect_results(stop=True)

    def _until_late(self, step: Step) -> float:
        """Seconds until the result of a step counts as lost."""
        if self.task is not None and step.rev != self.task.rev:
            return max(self._changed, self._resumed) + self.options.result_dropped - self._now()
        since = max(step.sent, self._last_result, self._resumed)
        patience = self.options.result + self.options.result_per_char * len(step.action.text or "")
        return since + patience - self._now()

    def _expect_results(self, *, stop: bool = False) -> None:
        """Sets the time limit for the steps that are out. While the person uses the computer, they rest."""
        if self._late_timer is not None:
            self._late_timer.cancel()
        self._late_timer = None
        waits = [self._until_late(s) for s in self._mine() if s.waiting]
        if waits and not stop and not self._paused:
            loop = asyncio.get_running_loop()
            self._late_timer = loop.call_later(max(0.01, min(waits)), self._results_are_late)

    def _results_are_late(self) -> None:
        """The step or its result got lost. Without this, the request would stay open for ever."""
        self._late_timer = None
        if self._paused:
            return  # the device holds them back too. The time starts again with "resume"
        for step in self._mine():
            if step.waiting and self._until_late(step) <= 0.002:
                self.counters["results_lost"] += 1
                ended = step.ends("unknown", self.frames.arrivals, self._now())
                self._take_in(replace(ended, assumed=True))
        self._expect_results()
