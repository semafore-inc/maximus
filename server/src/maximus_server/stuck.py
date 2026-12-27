"""What follows when steps do not work: another way, a fresh look, one question, and then the end.

Also one line in the log for each step: its kind, how it ended, and when. No label, text, app
or word.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from itertools import takewhile
from types import MappingProxyType

from . import messages as m
from .answers import Told
from .asked import was_asked
from .changes import has_changed
from .runtime import Publish
from .state import Turn
from .tasks import Step, could_not, describe, is_again, may_not_show, moves_on, same_place, told
from .trying import (
    MAY_BE_OUT,
    SCREEN_MOVED,
    TRIES,
    brought_something,
    how_far,
    is_something_else,
    is_still_there,
    is_worn_out,
    misses_in_a_row,
    what_failed,
    what_ran,
)

log = logging.getLogger("maximus.steps")

#: The reasons that the core gives. Anything else could hold what is on the screen, so the log says "other".
REASONS = frozenset(
    """
    already_denied app_not_found bad_element bad_fields element_unknown field_unknown label_too_long
    not_an_app_name not_fully_read not_ready old_rev own_controls person_said_no screen_moved secure_field
    security_settings tab_leaves_the_field target_changed target_not_found target_not_read task_finished
    too_much_to_review unfinished_speech unknown_kind unknown_task unknown_version
    """.split()  # noqa: SIM905
)
#: How often the device may turn the same step down before the person is asked.
ALIKE = 3
#: The same if its control was gone, and the app had to be opened again in between: somebody uses another one.
AWAY = 2
WAYS = "another control or name, a key, the menu, scrolling or open."
#: After so many answers in a row whose steps missed, the plan does not fit the screen, and a new one is made.
MISSES = 2
#: The most new plans for one request. Another one needs a step that did something since the last.
PLANS = 3
#: So long may the next picture take after the screen has changed: about a second, and its way.
NEXT_PICTURE = 1.2
#: What the model is told when it looks at the request afresh.
AFRESH = (
    "What you tried did not work, so look at the request afresh. This led nowhere: {failed}. "
    "First look what your steps changed. If that is something nobody asked for, such as a reply that is open "
    "now, a text that is gone or another view, put it right. Then do what was asked in another way: another "
    "control, a key, the menu or open. But if one of these steps may have sent, paid, saved or copied "
    "something, do not do that again in any way. If you cannot tell which person or thing is meant, ask."
)
#: What it is told besides, if one of its steps may have sent something.
OUT = " This may be out although nothing shows it, so do not send it again in any way: {steps}."


class Stuck(Told):
    """Counts what does not work. The model decides how to go on, until it has no way left."""

    _reasons: Mapping[str, str] = MappingProxyType({})  #: Why steps of this request did not run, for the log.

    _plans = 0  #: How often the model has looked at this request afresh.
    _planned_at = -1.0  #: When it did so last.

    @property
    def _in_vain(self) -> bool:
        """Whether a new plan has brought nothing, so that only the person can help."""
        if self.task is None or not self.task.afresh:
            return False
        since = [s for s in self._mine() if s.sent >= self._planned_at]
        return self._plans >= PLANS or not brought_something(since, self._worked)

    def _look_at_misses(self) -> bool:
        """A wrong name, a click that does nothing and a text without a field in a row are one problem.

        Whether the person was asked, or the request has ended.
        """
        if self._waits_for_the_person() or self._start_over:
            return False
        missed = self._missed_too_often()
        if not missed:
            return False
        last = max(missed, key=lambda step: step.ended)
        what = f"I {told(last.action)}, but I see no change." if last.idle else ""
        self._is_stuck("missed", last.action, what)
        # If words or a picture have to be read first, the model is asked after all. Otherwise nothing would.
        return self._waits_for_the_person() or self._failure is not None

    def _missed_too_often(self) -> list[Step]:
        """The steps since the last plan or answer, if so many missed that something else has to happen."""
        since = max(self._planned_at, self._asked_at, self._began[1])
        mine = [s for s in self._mine() if s.sent >= since and not self._is_excused(s)]
        most = self.options.max_setbacks if self._in_vain else MISSES
        again = self._wanted_again | self._too_soon
        return mine if misses_in_a_row(mine, self._worked, again) >= most else []

    def _waits_for_the_last(self, action: m.Action, turn: Turn) -> bool:
        """At the very end, the last step gets its time to show. One more would put the end off for ever."""
        if self.task is None or not (self.task.helped and self._in_vain and self._missed_too_often()):
            return False
        last = self._last_ended()
        if last is None or not self._has_time(last):
            return False
        self._briefing.note(f"not sent yet: {describe(action)}. First look what {last.short} did.")
        turn.ended = "look"
        self._go_on, self._rest_until = True, last.ended + self.options.proof
        return True

    def _is_from_an_old_picture(self, action: m.Action, turn: Turn) -> bool:
        """Whether the model writes a step again that did not fit, and its picture is from before that.

        The screen has changed there, and the next picture may show how. Until then, that is no failed try.
        """
        ended = [
            s.ended
            for s in self._did_not_fit()
            if same_place(action, s.action) or is_something_else(action, s)
        ]
        until = max(ended, default=-NEXT_PICTURE) + NEXT_PICTURE
        if turn.frame is None or self._now() >= until - 0.002:
            return False
        self._briefing.note(f"not sent again: {describe(action)}. Look at the newest picture first.")
        turn.ended = "look"
        self._go_on, self._rest_until = True, until
        self._awaited = (action, turn.frame)
        return True

    def _did_not_fit(self) -> list[Step]:
        """The steps whose control had moved or changed, and no newer picture shows yet what is there."""
        stale = [s for s in self._mine() if s.status == "stale"]
        return [s for s in stale if not (self._is_excused(s) or self._was_dropped(s) or self._shows(s))]

    def _gets_a_newer_picture(self) -> bool:
        stale = [s for s in self._mine() if s.status == "stale" and s.arrivals >= self._asked_with]
        if any(self._shows(s) and not (self._is_excused(s) or self._was_dropped(s)) for s in stale):
            self._go_on = True  # it came while the model was still writing
            return True
        latest = self.frames.latest
        last = max(self._did_not_fit(), key=lambda s: s.ended, default=None)
        if last is None or latest is None or self._now() >= last.ended + NEXT_PICTURE - 0.002:
            return False
        self._go_on, self._rest_until = True, last.ended + NEXT_PICTURE
        self._awaited = (last.action, latest)
        return True

    def _waits_for_the_person(self) -> bool:
        return self.task is None or self.task.state == "asking"

    def _is_excused(self, step: Step) -> bool:
        """Whether a step did not run for a reason that is no fault of the plan, such as an old picture."""
        reason = self._reasons.get(step.id, "target_")
        return step.status == "stale" and not reason.startswith("target_")

    def _count_setback(self, step: Step, reason: str | None) -> None:
        """Stops a plan whose step did not work, and asks the person when nothing works."""
        self._log_step(step, reason)
        if self.task is None or step.status == "cancelled":
            return
        if step.status == "done":
            insisted = self.task.insisted if moves_on(step.action) else 0
            self.task = replace(self.task, setbacks=0, turned_down=0, insisted=insisted)
            return
        self._gate.queue = []
        if step.put_off and self._times_put_off(step, reason) < ALIKE:
            pass  # it only has to wait for a look, but not for ever
        elif step.status == "stale":
            self.task = replace(self.task, turned_down=self.task.turned_down + 1)
            self._turned_down(step, reason)
        else:
            self.task = replace(self.task, setbacks=self.task.setbacks + 1)
            if self.task.setbacks >= self.options.max_setbacks:
                self._is_stuck("setbacks", step.action)
        self._look_at_misses()
        if self._turn is not None and self._turn.inputs:
            self._replace_work("step_failed")

    def _times_put_off(self, step: Step, reason: str | None) -> int:
        """How often this happened. A spot that moved counts only until a step runs, whichever spot it was."""
        if reason != SCREEN_MOVED:
            return sum(s.put_off and is_again(s.action, step.action) for s in self._mine())
        ended = [s for s in self._mine() if not s.action.draws and s.status not in ("sent", "cancelled")]
        moved = (self._reasons.get(s.id) == SCREEN_MOVED for s in reversed(ended))
        return sum(1 for _ in takewhile(bool, moved))

    def _turned_down(self, step: Step, reason: str | None) -> None:
        """The device did nothing, because the name or the place did not fit. That is no failed attempt."""
        if self.task is None:
            return
        alike = [
            s
            for s in self._mine()
            if (s.status, s.put_off) == ("stale", step.put_off)
            and is_again(s.action, step.action)
            and s.sent >= self._asked_at
        ]
        opened = [s for s in self._mine() if s.action.kind == "open_app" and s.sent > alike[0].sent]
        most = self.options.max_setbacks * (1 if self._in_vain else 2)
        if reason == "target_not_found" and len(alike) >= AWAY and opened:
            app = opened[-1].action.app or "that app"
            log.info("the person is asked (away). %s", self._last_steps())
            self._stop_and_ask(f"You are using another app. Shall I go on in {app}?")
        elif len(alike) >= ALIKE or self.task.turned_down >= most:
            self._is_stuck("turned_down", step.action)

    def _leads_nowhere(self, action: m.Action, turn: Turn) -> bool:
        """Has the model choose another way instead of a step that is known to lead nowhere."""
        since = max(self._asked_at, self._began[1])
        if self.task is None or action.draws:
            return False
        if self._waits_for_the_last(action, turn) or self._is_from_an_old_picture(action, turn):
            return True
        other = self._what_is_there(action, since)
        if other is not None:
            why = f", because {is_still_there(other)} another way: the right place, {WAYS}"
        elif not moves_on(action) and is_worn_out(action, self._mine(), since):
            why = f" led nowhere {TRIES} times, so it is not tried again. Choose another way: {WAYS}"
        else:
            return False
        self._insists(action, turn, f"not sent: {describe(action)}{why}")
        return True

    def _changed_nothing(self, action: m.Action, turn: Turn, ran: m.Action | None = None) -> None:
        did = f"I {told(action)}{self._where(action)}, but "
        if may_not_show(action):
            why = "it need not show on the screen. Go on, or take another way if something is missing"
            what = "I cannot see whether it worked."
        else:
            why = f"nothing shows. {MAY_BE_OUT} Otherwise take another way: {WAYS}"
            what = "I see no change."
        self._insists(action, turn, f"{what_ran(action, ran)}, but {why}", did + what)

    def _insists(self, action: m.Action, turn: Turn, note: str, what: str = "") -> None:
        """The model wants a step that is no use. After the second time, something else has to happen."""
        if self.task is None:
            return
        turn.ended, self._go_on = "look", True  # what follows counts on this step
        self._briefing.note(note)
        self.task = replace(self.task, insisted=self.task.insisted + 1)
        if self.task.insisted > 1:
            self._is_stuck("insisted", action, what, turn=turn)

    def _what_is_there(self, action: m.Action, since: float) -> m.Target | None:
        """The control at the place of this step, if it is another one and the screen is still as it was."""
        latest = self.frames.latest
        for step in reversed(self._mine()):
            if step.sent < since or not is_something_else(action, step):
                continue
            then = self.frames.newest_by(step.ended)
            if then is not None and latest is not None and not has_changed(then, latest, action):
                return step.found
        return None

    def _count_miss(self, step: Step) -> None:
        """A step ran, and the check says that it changed nothing."""
        if self.task is None:
            return
        self.task = replace(self.task, misses=self.task.misses + 1)
        if self.task.misses >= self.options.max_setbacks:
            did = f"I {told(step.action)}{self._where(step.action)}, but it did not work."
            self._is_stuck("misses", step.action, did)
        else:
            self._look_at_misses()

    def _ask_how_to_begin(self) -> bool:
        if self.task is None or self.task.helped:
            return False
        log.info("the person is asked (no_start)")
        self.task = replace(self.task, helped=True)
        self._errors = 0
        self._stop_and_ask("I did not understand that. What should I do first?")
        return True

    def _is_stuck(self, rule: str, action: m.Action, what: str = "", *, turn: Turn | None = None) -> None:
        """First the model looks at the request afresh, then the person is asked, and then it ends.

        ``turn`` is the answer that is being read, if that is where it showed.
        """
        if self.task is None:
            return
        self.counters[f"stuck_{rule}"] += 1
        where = self._where(action)
        if not self._in_vain:
            self._look_afresh(rule, turn)
            return
        if self.task.helped:
            text = what or how_far(self._mine(), action, where)
            self._give_up(text, self.runtime.publish, rule=rule)
            return
        log.info("the person is asked (%s). %s", rule, self._last_steps())
        self.task = replace(self.task, helped=True, setbacks=0, misses=0, turned_down=0, insisted=0)
        what = what or f"I could not {could_not(action)}{where}."
        self._stop_and_ask(f"{what} Shall I try something else?", turn)

    def _look_afresh(self, rule: str, turn: Turn | None) -> None:
        """One new look at the request, with the newest picture and a list of what was tried.

        It takes the place of the next question, which is shorter for it.
        """
        if self.task is None:
            return
        log.info("the model looks afresh (%s). %s", rule, self._last_steps())
        self.task = replace(self.task, afresh=True, setbacks=0, misses=0, turned_down=0, insisted=0)
        self._plans, self._planned_at = self._plans + 1, self._now()
        self._start_over = AFRESH.format(failed=what_failed(self._mine()) or "the last steps")
        out = dict.fromkeys(describe(s.action) for s in self._mine() if self._is_unsure(s))
        if out:
            self._start_over += OUT.format(steps="; ".join(out))
        self._drop_queue("what was tried before it did not work")
        if turn is None and self._turn is not None:
            self._replace_work("stuck")
        self._go_on = True

    def _is_unsure(self, step: Step) -> bool:
        """Whether a step may have sent something, and no picture shows it."""
        return step.status == "done" and self._may_be_out(step) and not self._shows_effect(step)

    def _stop_and_ask(self, question: str, turn: Turn | None = None) -> None:
        self._asked_at = self._now()
        if turn is None and self._turn is not None:
            self._replace_work("stuck")
        self._pause(question, self.runtime.publish)

    def _where(self, action: m.Action) -> str:
        """The app that was opened last for this request, if any."""
        opened = [s for s in self._mine() if s.action.kind == "open_app" and s.status == "done"]
        return f" in {opened[-1].action.app}" if opened and action.kind != "open_app" else ""

    def _change(self, title: str, *, kind: str = "changed") -> None:
        """Something else is wanted. Without a word of the person, the limits stay as they are."""
        super()._change(title, kind=kind)
        if self.task is not None and self._began[1] > self._planned_at:
            self._plans, self._planned_at = 0, -1.0
            self.task = replace(self.task, afresh=False)

    # ---- the log ---------------------------------------------------------------------------------

    def _log_step(self, step: Step, reason: str | None) -> None:
        if reason is not None:
            self._reasons = {**self._reasons, step.id: reason if reason in REASONS else "other"}
        took = (step.ended - step.sent) * 1000
        since = (step.sent - self._last_words) * 1000
        log.info(
            "step %s: %s, %.0f ms, sent %.0f ms after the last word%s",
            step.short, self._how(step), took, since, was_asked(step, reason),
        )  # fmt: skip

    def _log_check(self, step: Step, answer: str) -> None:
        log.info(
            "check of %s: %s, %.0f ms after it ended", step.short, answer, (self._now() - step.ended) * 1000
        )

    def _how(self, step: Step) -> str:
        reason = self._reasons.get(step.id)
        return f"{step.action.kind}, {step.status}" + (f" ({reason})" if reason else "")

    def _last_steps(self) -> str:
        steps = [s for s in self._mine() if not s.action.draws][-4:]
        lines = (f"{self._how(s)}{', check ' + s.verdict if s.verdict else ''}" for s in steps)
        return f"Last steps: {'; '.join(lines) or 'none'}"

    def _fail(self, text: str, publish: Publish, *, about_step: bool = False, rule: str = "other") -> None:
        if not self._speaking:
            log.info("a request failed (%s). %s", rule, self._last_steps())
        super()._fail(text, publish, about_step=about_step, rule=rule)

    def _start_clean(self) -> None:
        super()._start_clean()
        self._reasons, self._start_over = {}, ""
        self._plans, self._planned_at = 0, -1.0
