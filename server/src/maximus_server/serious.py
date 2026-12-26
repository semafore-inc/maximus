"""A step that cannot be taken back runs once. Only the person can let it run again, and no picture can."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from types import MappingProxyType

from . import messages as m
from .holding import Holder
from .lines import BadLine, parse_line
from .models import ModelError
from .moved import is_one_more
from .state import Turn
from .tasks import Step, describe, hits_the_same, is_again, moves_on, near, presses_again, same_place, told
from .trying import only_fills_in

log = logging.getLogger("maximus.steps")


class Serious(Holder):
    """The part of a session that lets a serious step run once."""

    _known_at: Mapping[str, frozenset[str]] = MappingProxyType({})  #: The sentences from before each step.
    _put: str = ""  #: What the person was asked last.
    _about: tuple[str, str] = ("", "")  #: The step that the last such question was about, and the question.
    _judged: frozenset[tuple[str, str]] = frozenset()  #: What they said after a step, once it was understood.

    _followed: tuple[m.Action, ...] = ()  #: Those in a dialog that a step opened, see :meth:`_came_up`.

    def _start_clean(self) -> None:
        super()._start_clean()
        self._followed = ()
        self._known_at = {}
        self._put = ""
        self._about = ("", "")
        self._judged = frozenset()

    def _remember_words(self, step: str) -> None:
        """Only what is said from now on can ask for this step again, so no yes to its card."""
        known = frozenset(self.task.utterances if self.task is not None else ()) | frozenset(self._open)
        self._known_at = {**self._known_at, step: known}

    def _ran_before(self, action: m.Action, turn: Turn) -> Step | None:
        """The serious step that this would do once more. Two buttons in one answer are two steps."""
        same = [s for s in self._mine() if self._does_the_same(action, s)]
        last = max(filter(self._has_run, same), key=lambda s: s.sent, default=None)
        if last is None or not self._needs_a_yes(last):
            return None
        if last.sent >= turn.at and not near(action, last.action):
            return None
        return None if self._came_up(action, last, turn) or self._is_another(action, last) else last

    def _came_up(self, action: m.Action, last: Step, turn: Turn) -> bool:
        """Whether this is, say, "Delete" in the dialog that ``last`` opened. The core judges that one.

        One such control may follow a step, and none may follow that one: a growing list would never end.
        """
        if turn.frame is None or any(same_place(last.action, one) for one in self._followed):
            return False
        if not is_one_more(
            action, last.action, self.frames.names(last.frame or 0), self.frames.names(turn.frame.number)
        ):
            return False
        self._followed = (*self._followed, action)
        return True

    @staticmethod
    def _does_the_same(action: m.Action, step: Step) -> bool:
        """Whether this is the same step, or Return after a serious click: it may well send the same text."""
        if is_again(action, step.action) or hits_the_same(action, step.action):
            return True
        presses = action.keys == ("enter",) and step.action.kind == "click"
        return step.serious is True and (presses or presses_again(action, step.action))

    @staticmethod
    def _has_run(step: Step) -> bool:
        failed_late = step.status == "failed" and step.serious is True
        return step.status == "done" or failed_late or (step.status == "unknown" and step.verdict == "yes")

    def _needs_a_yes(self, step: Step) -> bool:
        """Whether a step is serious, or the person was asked about it, so that they decide."""
        if self._may_be_out(step) or step.id in self._asked_whether:
            return True
        if step.assumed and not moves_on(step.action):
            return True  # its result got lost, and with it what the core knows about it
        return step.sent < self._asked_at and not self._shows_effect(step)

    def _is_another(self, action: m.Action, last: Step) -> bool:
        """Whether this is the next of several: another text, or another thing after one that worked.

        If the same form was only filled in again, that is the same message.
        """
        mine = [s for s in self._mine() if not s.action.draws]
        texts = {s.action.text for s in mine if s.action.kind == "type" and s.sent < last.sent}
        since = [s for s in mine if s.sent > last.sent and s.status in ("sent", "done", "unknown")]
        if any(s.action.kind == "type" and s.action.text not in texts for s in since):
            return True
        if last.serious is None and not near(action, last.action):
            return True  # only its name speaks for it, and "Remove" may be meant many times
        between = (s.action for s in since if not only_fills_in(s))
        others = not all(same_place(one, last.action) for one in (action, *between))
        return others and (last.verdict == "yes" or not self._may_be_out(last))

    def _hold_serious(self, action: m.Action, last: Step, turn: Turn) -> bool:
        """The model looks once the step had its time. If it still wants it, the person is asked, once.

        Whether this step stays here. It goes out if the person wants it once more.
        """
        if last.id in self._wants_again:
            return False
        self._wanted_again |= {last.id}  # so somebody looks what it did
        until = last.ended + self.options.proof
        if turn.at < until - 0.002:
            self._wait_for_effect(action, until, turn)
            self._awaited = (action, turn.frame) if turn.frame is not None else None
        elif last.id in self._asked_whether or last.sent < self._asked_at:
            self._briefing.note(f"the person has not clearly said to do {describe(action)} again")
            self._wait_for_picture(action, last.action)
        else:
            self._asked_whether |= {last.id}
            self._remember_words(last.id)  # what was said before is no answer to this question
            seen = "" if last.verdict == "yes" else ", but I can't see that it worked"
            question = f"I {told(last.action)}{seen}. Shall I do it again?"
            self._pause(question, self.runtime.publish)
            self._about = (last.id, question)
        return True

    def _withdraw_question(self, step: Step) -> None:
        """The lost result has come, and the step was not serious. So nobody has to decide.

        Not if the person has answered, or is speaking: then their words count.
        """
        if step.serious is not False or self._about != (step.id, self._question) or self._open:
            return
        if self.task is None or self.task.state != "asking" or self._way_out.held:
            return
        self.counters["question_withdrawn"] += 1
        self._asked_whether -= {step.id}
        self._question, self._about = "", ("", "")
        self._briefing.note(f"the question about {step.short} is withdrawn. Do it again if it is needed")
        self._announce(state="working")

    async def _hear_if_again(self, raw: str, turn: Turn) -> None:
        """If this line would do a serious step once more: finds out whether the person has asked for that.

        A model judges only their words, so that it works in every language, and a picture has no say in it.
        """
        try:
            action = parse_line(raw).action
        except BadLine:
            return
        last = self._ran_before(action, turn) if action is not None else None
        if last is None or last.id in self._wants_again:
            return
        words = self._said_after(last, turn)
        if not words or (last.id, words) in self._judged:
            return
        try:
            async with asyncio.timeout(self.options.check):
                wanted = await self._checker.wants_again(describe(last.action), self._put, words)
        except (ModelError, TimeoutError) as error:
            log.warning("nobody could tell whether the person wants it again: %s", type(error).__name__)
            return
        self.counters["asked_if_again"] += 1
        self._judged |= {(last.id, words)}
        if wanted:
            self._wants_again |= {last.id}

    def _said_after(self, step: Step, turn: Turn) -> str:
        """What the person has said and finished since this step was sent, as far as the model has read it."""
        before = self._known_at.get(step.id, frozenset())
        new = tuple(name for name in turn.read if name not in before and name not in self._open)
        heard = map(self._transcript.get, self._transcript.newest_last(new))
        return ". ".join(one.text for one in heard if one is not None and not one.aside)
