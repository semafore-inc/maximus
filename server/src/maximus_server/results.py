"""How the steps ended that the device was sent, and what follows if it never says."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace

from . import messages as m
from .runtime import Publish
from .seeing import Frame
from .stuck import Stuck
from .tasks import Step, describe, told
from .trying import needs_a_field, role_only

log = logging.getLogger("maximus.steps")

#: The device says so only of a step that did nothing.
#: Why the device did not press a key: the text before it may be in a wrong field, and nobody has looked yet.
FIELD_UNKNOWN = "field_unknown"
DID_NOTHING = frozenset({"cancelled", "stale", "refused", "denied"})


class Results(Stuck):
    """Takes in results. :class:`~maximus_server.listener.Listener` adds the words."""

    _late_timer: asyncio.TimerHandle | None = None
    _resumed: float = -1.0  #: When the person last let us go on.
    _changed = 0.0  #: When ``rev`` was last raised.
    _last_result = 0.0  #: Steps run one after the other, so the time of each starts again with this.
    #: Steps that the person did not change, see :meth:`_take_back`.
    _taken_back: frozenset[str] = frozenset()

    def result(self, result: m.Result) -> None:
        """How an action ended."""
        step = self.steps.get(result.id) or self._past.get(result.id)
        if result.epoch < self.epoch or step is None or not (step.status == "sent" or step.assumed):
            self.counters["result_ignored"] += 1
            return
        over = self.task is None or step.task != self.task.id
        if over and result.status == "denied":  # the person's "no" counts all the same
            self._gate.refuse(step.action, during=self._open, by_person=True, old=1)
        ran = result.status == "done"
        ended = step.ends(
            result.status,
            self.frames.arrivals,
            self._now(),
            after=result.frame,
            found=result.target,
            missed=result.no_field and not result.field_unknown and ran and needs_a_field(step.action),
            astray=result.field_unknown and ran and step.action.kind == "type",
            put_off=result.status == "stale" and result.reason == FIELD_UNKNOWN,
        )
        if step.id in self._past:
            self._past = {name: past for name, past in self._past.items() if name != step.id}
            return
        self._last_result = self._now()
        if ended.status == "stale" and result.reason == "target_changed":
            log.info(
                "%s was turned back: %s on a %s, there is a %s, check %s",
                step.short,
                step.action.kind,
                role_only(step.action.target),
                role_only(result.target),
                result.check or "unknown",
            )
        if ended.astray:
            self._wanted_again |= {ended.id}  # the check looks where the text is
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
        self._note_left_app(step)
        older = step.rev != self.task.rev
        if not older or step.status not in ("cancelled", "stale"):
            self._note_result(step, reason)
            self._go_on = True
        if not older:
            self._count_setback(step, reason)
        elif step.status not in DID_NOTHING:
            self._plan_again()
        elif step.id in self._recalled and step.status in ("cancelled", "stale"):
            self._briefing.note(f"not sent, because more was said: {describe(step.action)}.")
            self._go_on = True
        elif step.id in self._taken_back and step.status in ("cancelled", "stale"):
            self._let_go(step)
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

    # ---- results that do not come --------------------------------------------------------------

    def _raise_rev(self, kind: str, note: str, **detail: str) -> None:
        self._changed = self._now()  # the device has to answer for each step from now on
        super()._raise_rev(kind, note, **detail)
        self._expect_results()

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        super()._send(action, frame, publish)
        self._expect_results()

    def _stop_timers(self) -> None:
        super()._stop_timers()
        self._expect_results(stop=True)

    def _until_late(self, step: Step) -> float:
        """Seconds until a step is taken back, or until the device should have answered that."""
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
        """The step or its result got lost, or the person has not said yes to it.

        Without this, the request would stay open for ever.
        """
        self._late_timer = None
        if self._paused:
            return  # the device holds them back too. The time starts again with "resume"
        if self.task is None:
            return
        rev = self.task.rev
        late = [s for s in self._mine() if s.waiting and self._until_late(s) <= 0.002]
        lost = [s for s in late if s.rev != rev]
        if lost:
            self.counters["results_lost"] += len(lost)
            self._changed = self._now()  # what the person says meanwhile gives it this much time again
            self._cannot_tell(lost)
        elif late:
            self._take_back()
        self._expect_results()

    def _take_back(self) -> None:
        """Nobody can say yes to it any more. See :meth:`_let_go` for what follows."""
        if self.task is None:
            return
        out = [s for s in self._mine() if s.waiting]
        self.counters["taken_back"] += 1
        self.task = replace(self.task, setbacks=self.task.setbacks + 1)
        if self.task.setbacks >= self.options.max_setbacks:
            self._cannot_tell(out)
            return
        self._taken_back = frozenset(s.id for s in out)
        names = ", ".join(s.short for s in out)
        self._raise_rev("taken_back", f"There was no news of {names} for a long time.")

    def _let_go(self, step: Step) -> None:
        """The device has dropped a step that we took back. Nearly always, the person had not said yes to it.

        They were asked once. They may be away, so nobody asks them again unless they have spoken since.
        """
        self._briefing.note(f"{step.short} was taken back and did nothing. Is it still needed?")
        self._go_on = True
        if self._older_runs():
            return  # another one may have run after all
        back = [s for s in self._mine() if s.id in self._taken_back]
        away = self._began[1] <= min(s.sent for s in back)
        if away and all(s.status in ("cancelled", "stale") for s in back):
            why = "because nobody answered for a long time. Tell me if you still want it."
            text = f"I have not {told(back[0].action)}, {why}"
            self._give_up(text, self.runtime.publish, about_step=False, rule="no_result")

    def _cannot_tell(self, steps: list[Step]) -> None:
        """Ends the request, and with it every step on the device. The person decides about them."""
        did = " and ".join(told(s.action) for s in steps[-3:])
        text = f"I do not know whether I {did}. Please have a look, and tell me if I should do it again."
        self._give_up(text, self.runtime.publish, about_step=False, rule="no_result")
