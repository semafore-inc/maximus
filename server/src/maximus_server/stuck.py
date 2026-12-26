"""What follows when steps do not work: another way, a fresh look, one question, and then the end.

Also one line in the log for each step: its kind, how it ended, and when. No label, text, app
or word.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from . import messages as m
from .changes import has_changed
from .runtime import Publish
from .speed import Timed
from .state import Turn
from .tasks import Step, could_not, describe, is_again, may_not_show, moves_on, told
from .trying import TRIES, how_far, is_something_else, is_still_there, is_worn_out, what_failed

log = logging.getLogger("maximus.steps")

#: The reasons that the core gives. Anything else could hold what is on the screen, so the log says "other".
REASONS = frozenset(
    """
    already_denied app_not_found bad_element bad_fields element_unknown label_too_long not_an_app_name
    not_fully_read not_ready old_rev own_controls person_said_no secure_field security_settings
    tab_leaves_the_field target_changed target_not_found target_not_read task_finished
    too_much_to_review unfinished_speech unknown_kind unknown_task unknown_version
    """.split()  # noqa: SIM905
)
#: How often the device may turn the same step down before the person is asked.
ALIKE = 3
#: The same if its control was gone, and the app had to be opened again in between: somebody uses another one.
AWAY = 2
WAYS = "another control or name, a key, the menu, scrolling or open."
#: What the model is told when it looks at the request afresh.
AFRESH = (
    "What you tried did not work, so look at the request afresh. This led nowhere: {failed}. "
    "First look what your steps changed. If that is something nobody asked for, such as a reply that is open "
    "now, a text that is gone or another view, put it right. Then do what was asked in another way: another "
    "control, a key, the menu or open. If you cannot tell which person or thing is meant, ask."
)


class Stuck(Timed):
    """Counts what does not work. The model decides how to go on, until it has no way left."""

    _reasons: Mapping[str, str] = MappingProxyType({})  #: Why steps of this request did not run, for the log.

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
        if step.status == "stale":
            self.task = replace(self.task, turned_down=self.task.turned_down + 1)
            self._turned_down(step, reason)
        else:
            self.task = replace(self.task, setbacks=self.task.setbacks + 1)
            if self.task.setbacks >= self.options.max_setbacks:
                self._is_stuck("setbacks", step.action)
        if self._turn is not None and self._turn.inputs:
            self._replace_work("step_failed")

    def _turned_down(self, step: Step, reason: str | None) -> None:
        """The device did nothing, because the name or the place did not fit. That is no failed attempt."""
        if self.task is None:
            return
        alike = [
            s
            for s in self._mine()
            if s.status == "stale" and is_again(s.action, step.action) and s.sent >= self._asked_at
        ]
        opened = [s for s in self._mine() if s.action.kind == "open_app" and s.sent > alike[0].sent]
        most = self.options.max_setbacks * (1 if self.task.afresh else 2)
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
        other = self._what_is_there(action, since)
        if other is not None:
            why = f", because {is_still_there(other)} another way: the right place, {WAYS}"
        elif not moves_on(action) and is_worn_out(action, self._mine(), since):
            why = f" led nowhere {TRIES} times, so it is not tried again. Choose another way: {WAYS}"
        else:
            return False
        self._insists(action, turn, f"not sent: {describe(action)}{why}")
        return True

    def _changed_nothing(self, action: m.Action, turn: Turn) -> None:
        did = f"I {told(action)}{self._where(action)}, but "
        if may_not_show(action):
            why = "it need not show on the screen. Go on, or take another way if something is missing"
            what = "I cannot see whether it worked."
        else:
            why = f"it changed nothing on the screen, so it is not tried again. Choose another way: {WAYS}"
            what = "I see no change."
        self._insists(action, turn, f"not sent again: {describe(action)} is done, but {why}", did + what)

    def _insists(self, action: m.Action, turn: Turn, note: str, what: str = "") -> None:
        """The model wants a step that is no use. After the second time, it looks at the request afresh."""
        if self.task is None:
            return
        turn.ended, self._go_on = "look", True  # what follows counts on this step
        self._briefing.note(note)
        self.task = replace(self.task, insisted=self.task.insisted + 1)
        if self.task.insisted > (0 if self.task.afresh else 1):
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
        if not self.task.afresh:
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
        self._start_over = AFRESH.format(failed=what_failed(self._mine()) or "the last steps")
        self._drop_queue("what was tried before it did not work")
        if turn is None and self._turn is not None:
            self._replace_work("stuck")
        self._go_on = True

    def _stop_and_ask(self, question: str, turn: Turn | None = None) -> None:
        self._asked_at = self._now()
        if turn is None and self._turn is not None:
            self._replace_work("stuck")
        self._pause(question, self.runtime.publish)

    def _where(self, action: m.Action) -> str:
        """The app that was opened last for this request, if any."""
        opened = [s for s in self._mine() if s.action.kind == "open_app" and s.status == "done"]
        return f" in {opened[-1].action.app}" if opened and action.kind != "open_app" else ""

    # ---- the log ---------------------------------------------------------------------------------

    def _log_step(self, step: Step, reason: str | None) -> None:
        if reason is not None:
            self._reasons = {**self._reasons, step.id: reason if reason in REASONS else "other"}
        took = (step.ended - step.sent) * 1000
        since = (step.sent - self._last_words) * 1000
        log.info(
            "step %s: %s, %.0f ms, sent %.0f ms after the last word",
            step.short,
            self._how(step),
            took,
            since,
        )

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
