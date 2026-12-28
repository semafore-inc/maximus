"""How the steps ended that the device was sent, and what follows if it never says."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from . import messages as m
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .stuck import REASONS, WAYS, Stuck
from .tasks import Step, could_not, describe, same_place, told
from .trying import FIELD_UNKNOWN, SCREEN_MOVED, how_far, needs_a_field
from .turned_back import note_turned_back

#: How often to look whether the person has finished speaking, before they are told something.
LISTENS_S = 0.25
#: The device says so only of a step that did nothing.
DID_NOTHING = frozenset({"cancelled", "stale", "refused", "denied"})
#: So often the device may turn the same step down for the same reason. Then it is not sent like that again.
SAME_REFUSALS = 2
#: Why the device did not do it, for the model. Its other reasons are no fault of the step.
_WHY = {
    "target_not_found": "that control was not at that place",
    "target_changed": "another control was at that place",
    "target_not_read": "the control at that place could not be read",
}
_FIELD_FIRST = (
    "Click the field first and look at the newest picture: it may have another name or place, or it takes "
    "no text. Or take another way"
)


class Results(Stuck):
    """Takes in results. :class:`~maximus_server.listener.Listener` adds the words."""

    _late_timer: asyncio.TimerHandle | None = None
    _resumed: float = -1.0  #: When the person last let us go on.
    _changed = 0.0  #: When ``rev`` was last raised.
    _last_result = 0.0  #: Steps run one after the other, so the time of each starts again with this.
    #: Steps that the person did not change, see :meth:`_take_back`.
    _taken_back: frozenset[str] = frozenset()
    _told_waits: str | None = None  #: The request whose person has heard that we wait for the device.

    _told_refused: frozenset[str] = frozenset()  #: Refusals of which the model has heard that they are final.

    # ---- the same refusal again ----------------------------------------------------------------

    def _refused_alike(self, action: m.Action) -> tuple[Step, ...]:
        """The times that the device turned this same step down for the reason of the last time, in a row.

        The same name at another place is another step. One that ran in between starts the count again, and
        so does another reason. Another step in between does not, nor do new words: the device would say the
        same.
        """
        same = [s for s in self._mine() if same_place(s.action, action)]
        ran = max((s.sent for s in same if s.status == "done"), default=-1.0)
        turned = [s for s in same if s.sent > ran and self._turned_it_down(s)]
        reasons = [self._reasons.get(s.id) for s in turned]
        alike = [s for s, reason in zip(turned, reasons, strict=True) if reason == reasons[-1]]
        return tuple(alike) if reasons and reasons[-1] is not None else ()

    def _turned_it_down(self, step: Step) -> bool:
        """Whether the device did nothing because of the step itself, not for an old picture or a change."""
        refused = step.status in ("stale", "failed") and not step.put_off
        return refused and not (self._is_excused(step) or self._was_dropped(step))

    def _leads_nowhere(self, action: m.Action, turn: Turn) -> bool:
        """Also if the device turned it down twice, whatever ran or was said in between."""
        return super()._leads_nowhere(action, turn) or self._is_refused_for_good(action, turn)

    def _is_refused_for_good(self, action: m.Action, turn: Turn) -> bool:
        """Whether this step is left out, because the device said the same of it twice.

        The first time the model hears plainly what failed. If it writes the step again, the person is asked,
        and their answer gives it one more try. After that the request ends with the reason.
        """
        if action.draws or self.task is None:
            return False
        alike = self._refused_alike(action)
        if len(alike) < SAME_REFUSALS or self._asked_at > alike[-1].ended:
            return False
        self.counters["blocked_same_refusal"] += 1
        turn.ended, self._go_on = "look", True  # what follows counted on this step
        if alike[-1].id in self._told_refused or self.task.helped:
            self._person_decides(action, turn)
            return True
        self._told_refused |= {alike[-1].id}
        why = _WHY.get(self._reasons.get(alike[-1].id, ""), "it could not be done")
        way = _FIELD_FIRST if action.kind == "type" else "Take another way"
        self._briefing.note(
            f"not sent: {describe(action)}. The device turned it down {len(alike)} times, each time because "
            f"{why}, so it will not work like this. Do not write it again. {way}: {WAYS}"
        )
        return True

    def _person_decides(self, action: m.Action, turn: Turn) -> None:
        """The model insists on a step that the device does not take. Only the person can help now."""
        if self.task is None:
            return
        self.counters["stuck_same_refusal"] += 1
        where = self._where(action)
        if self.task.helped:
            self._give_up(how_far(self._mine(), action, where), self.runtime.publish, rule="same_refusal")
            return
        self.task = replace(self.task, helped=True, setbacks=0, misses=0, turned_down=0, insisted=0)
        self._stop_and_ask(f"I could not {could_not(action)}{where}. Shall I try something else?", turn)

    def _start_clean(self) -> None:
        super()._start_clean()
        self._told_refused = frozenset()

    # ---- results -------------------------------------------------------------------------------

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
            put_off=result.status == "stale" and result.reason in (FIELD_UNKNOWN, SCREEN_MOVED),
            serious=result.serious,
        )
        if step.id in self._past:
            self._past = {name: past for name, past in self._past.items() if name != step.id}
            return
        self._last_result = self._now()
        note_turned_back(step, result)
        self._note_reading(ended, result.read)
        if ended.astray or ended.serious:
            self._wanted_again |= {ended.id}  # the check looks where the text is, or whether it is out
        self._remember_words(ended.id)
        self._withdraw_question(ended)
        self._take_in(ended, result.reason)
        self._expect_results()

    def _take_in(self, step: Step, reason: str | None = None) -> None:
        """Notes how a step ended, and goes on from there."""
        self.steps[step.id] = step
        self._gate.doubtful = {k: v for k, v in self._gate.doubtful.items() if k != step.id}
        self.log.add(
            "result",
            step.task,
            step.rev,
            step=step.short,
            status=step.status,
            reason=reason if reason in REASONS else None,
        )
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
        return self._until_no_news(step) - self.options.no_news + self.options.result

    def _until_no_news(self, step: Step) -> float:
        """Seconds until the person should hear that the device has not said what became of this step."""
        since = max(step.sent, self._last_result, self._resumed)
        patience = self.options.no_news + self.options.result_per_char * len(step.action.text or "")
        return since + patience - self._now()

    def _tell_what_it_waits_for(self) -> None:
        """The device may be asking the person, or it is gone. We cannot know which, so this fits both."""
        out = self._not_told_of()
        if self.task is None or not out or min(map(self._until_no_news, out)) > 0.002 or self._listens():
            return
        self._told_waits = self.task.id
        self.counters["no_news"] += 1
        what = could_not(min(out, key=lambda s: s.sent).action)
        text = f"I am waiting for your computer to {what}. If it asks you something, please answer."
        before = self._reply
        self._say(m.Reply(text), self.runtime.publish)
        self._reply = before  # it may be over when the device connects again

    def _listens(self) -> bool:
        """Whether somebody is speaking, or waits for an answer to what they said.

        To speak then would answer it before anybody has read it, and a hidden question card would come back.
        """
        named = self.task is not None and self._way_out.named(self.epoch, self.task.id, self._asks.newest)
        return self._unfinished or not named

    def _not_told_of(self) -> list[Step]:
        """The steps that are out, unless the person has heard of that in this request."""
        if self.task is None or self._told_waits == self.task.id:
            return []
        return [s for s in self._mine() if s.waiting and s.rev == self.task.rev]

    def _expect_results(self, *, stop: bool = False) -> None:
        """Sets the time limit for the steps that are out. While the person uses the computer, they rest."""
        if self._late_timer is not None:
            self._late_timer.cancel()
        self._late_timer = None
        waits = [self._until_late(s) for s in self._mine() if s.waiting]
        soonest = LISTENS_S if self._listens() else 0.0
        waits += [max(self._until_no_news(s), soonest) for s in self._not_told_of()]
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
        self._tell_what_it_waits_for()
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
