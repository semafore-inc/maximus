"""What follows when steps do not work: another way, one question to the person, and only then the end.

Also one line in the log for each step: its kind, how it ended, and when. No label, text, app
or word.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from . import messages as m
from .prompt import quoted
from .runtime import Publish
from .speed import Timed
from .tasks import Step, could_not, is_again, told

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


class Stuck(Timed):
    """Counts what does not work. The model decides how to go on, until it has no way left."""

    _reasons: Mapping[str, str] = MappingProxyType({})  #: Why steps of this request did not run, for the log.

    def _count_setback(self, step: Step, reason: str | None) -> None:
        """Stops a plan whose step did not work, and asks the person when nothing works."""
        self._log_step(step, reason)
        if self.task is None or step.status == "cancelled":
            return
        if step.status == "done":
            self.task = replace(self.task, setbacks=0, turned_down=0)
            return
        self._gate.queue = []
        if step.status == "stale":
            self.task = replace(self.task, turned_down=self.task.turned_down + 1)
            self._turned_down(step, reason)
        else:
            self.task = replace(self.task, setbacks=self.task.setbacks + 1)
            if self.task.setbacks >= self.options.max_setbacks:
                self._is_stuck("setbacks", f"I could not {could_not(step.action)}{self._where(step)}.")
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
        if reason == "target_not_found" and len(alike) >= AWAY and opened:
            app = opened[-1].action.app or "that app"
            log.info("the person is asked (away). %s", self._last_steps())
            self._stop_and_ask(f"You are using another app. Shall I go on in {app}?")
        elif len(alike) >= ALIKE or self.task.turned_down >= 2 * self.options.max_setbacks:
            self._is_stuck("turned_down", f"I could not {could_not(step.action)}{self._where(step)}.")

    def _count_miss(self, step: Step) -> None:
        """A step ran, and the check says that it changed nothing."""
        if self.task is None:
            return
        self.task = replace(self.task, misses=self.task.misses + 1)
        if self.task.misses >= self.options.max_setbacks:
            did = f"I {told(step.action)}{self._where(step)}, but it did not work."
            self._is_stuck("misses", did)

    def _is_stuck(self, rule: str, what: str) -> None:
        """Asks the person once. If that did not help either, the request ends and says what did not work."""
        if self.task is None:
            return
        self.counters[f"stuck_{rule}"] += 1
        if self.task.helped:
            self._give_up(f"{what} Please have a look.", self.runtime.publish, rule=rule)
            return
        log.info("the person is asked (%s). %s", rule, self._last_steps())
        self.task = replace(self.task, helped=True, setbacks=0, misses=0, turned_down=0)
        self._stop_and_ask(f"{what} Shall I try something else?")

    def _stop_and_ask(self, question: str) -> None:
        self._asked_at = self._now()
        if self._turn is not None:
            self._replace_work("stuck")
        self._pause(question, self.runtime.publish)

    def _where(self, step: Step) -> str:
        """The app that was opened last for this request, if any."""
        opened = [
            s for s in self._mine() if s.action.kind == "open_app" and s.status == "done" and s is not step
        ]
        return f" in {opened[-1].action.app}" if opened and step.action.kind != "open_app" else ""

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
        self._reasons = {}


def real_name(target: m.Target | None) -> str:
    """What the control is really called, for the model. It is text from the screen, so it is quoted."""
    if target is None:
        return ""
    called = f"{quoted(target.label)}, and its role is {quoted(target.role)}"
    return f". What is there is called {called}. Write the step again with that name if you mean it"
