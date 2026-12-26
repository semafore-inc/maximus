"""Steps that do not go to the device now: they wait, they are left out, or the person is asked first."""

from __future__ import annotations

from dataclasses import replace

from . import messages as m
from .changes import has_changed
from .gate import NO_PICTURE
from .proof import Prover
from .rules import needs_finished_speech, plain
from .seeing import Frame
from .state import Turn
from .tasks import Step, describe, hits_the_same, is_again, is_named, may_not_show, opens
from .trying import AIMS, aims_anew


class Holder(Prover):
    """The part of a session that keeps steps back."""

    _looked: bool = False  #: Whether a step was held for a newer picture since the last one went out.

    # ---- what is still being said ------------------------------------------------------------

    def _must_hear_all(self, action: m.Action) -> bool:
        """Whether a step must not start from half a sentence."""
        return needs_finished_speech(action) or (
            action.kind == "type" and self._is_being_said(action.text or "")
        )

    def _is_being_said(self, text: str) -> bool:
        """Whether an unfinished sentence ends with this text, so that more of it may follow."""
        words = plain(text).split()
        said = (plain(self._transcript.text(name)).split() for name in self._open)
        return bool(words) and any(one[-len(words) :] == words for one in said)

    # ---- a screen that may have changed ---------------------------------------------------------

    def _look_first(self, action: m.Action, frame: Frame, before: m.Action | None = None) -> bool:
        """Whether the model has to see a newer picture before this step goes out.

        The device compares the label of a control with the real one, so a click needs no other look. Text and
        keys go to whatever has the focus. They are held once if the screen has changed, and then go out even
        if a video plays on. ``before`` is the step before it in the same answer.
        """
        if action.draws or action.kind in ("scroll", "open_app"):
            return False
        if self._turn is not None and self._turn.lost and not is_named(action):
            why = "a step before it was not in the format"
        elif before is not None and opens(before) and not is_named(action):
            why = "the step before it may have opened something"
        elif not self._looked and self._is_for_another_screen(action, frame):
            self._looked, why = True, "the screen has changed since you were asked"
        else:
            return False
        self.counters["looked_first"] += 1
        self._drop_queue("the screen has changed")
        self._briefing.note(
            f"not sent: {describe(action)}, because {why}. Look at the newest picture. "
            "Write the step again if it is still right there."
        )
        self._finishing = self._was_done = None
        if self._turn is not None:
            self._turn.ended = "look"
        self._go_on = True
        return True

    def _wait_for_effect(self, action: m.Action, ended: float, turn: Turn) -> None:
        """A program may need a moment, and something else may move meanwhile: a new picture proves little."""
        self._briefing.note(
            f"not sent again: {describe(action)} is done. The program may need a moment to show it."
        )
        turn.ended = "look"
        self._go_on, self._rest_until = True, ended + self.options.proof

    def _missed_before(self, action: m.Action, same: list[Step]) -> list[Step]:
        """Clicks that changed nothing on the screen, if this one aims at another place than all of them."""
        aimed = [s for s in same if s.action.kind == action.kind]
        beside = [s for s in aimed if aims_anew(action, s) and not self._shows_effect(s)]
        return beside if len(beside) == len(aimed) < AIMS else []

    def _is_for_another_screen(self, action: m.Action, frame: Frame) -> bool:
        latest = self.frames.latest
        checked = action.kind not in ("type", "key") and is_named(action)
        if checked or latest is None or frame is NO_PICTURE:
            return False
        ours = any(s.frame == frame.number and not s.action.draws for s in self._mine())
        return not ours and has_changed(frame, latest, action)

    def _start_clean(self) -> None:
        super()._start_clean()
        self._looked = False

    # ---- a step that changes nothing ----------------------------------------------------------

    def _tell_no_effect(self) -> bool:
        """Tells the model which of its steps left the screen as it was. "Done" only says that they ran.

        Whether the person has to help now, so that the model is not asked.
        """
        for step in self._mine():
            if step.idle or step.unsure or not self._left_all_as_it_was(step):
                continue
            out = self._may_be_out(step)
            self.steps = {**self.steps, step.id: replace(step, idle=not out, unsure=out)}
            if out:
                then = "It may be out all the same, so do not send it again"
            else:
                then = (
                    "That was no use, and the same again is none either. "
                    "Take another way: a key, the menu, scrolling or another control"
                )
            self._briefing.note(f"{step.short} ran, but the screen looks the same as before it. {then}")
        return self._look_at_misses()

    def _look_at_misses(self) -> bool:
        """What follows if one step after the other misses. :class:`~maximus_server.stuck.Stuck` does it."""
        raise NotImplementedError

    def _left_all_as_it_was(self, step: Step) -> bool:
        """Whether a step ran and no picture since then differs from the one before it.

        A program may need a moment, so this is not said too early: the model would do the same in another
        way, and it would happen twice. Not to send something again cannot be said too early.
        """
        if step.status != "done" or step.action.draws or step.missed or may_not_show(step.action):
            return False
        patience = self.options.after_step if self._may_be_out(step) else self.options.proof
        return self._now() >= step.ended + patience - 0.002 and not self._shows_effect(step)

    def _hold_unseen(self, action: m.Action, same: list[Step], mine: list[Step], turn: Turn) -> bool:
        """Whether the model writes a step again that ran and has changed nothing that anybody could see.

        ``same`` are those of ``mine`` that are the same step. So is a click at the same place.
        """
        ran = [s for s in mine if s.status == "done" and (s in same or hits_the_same(s.action, action))]
        still = [s for s in ran if s.id in turn.unseen and not self._shows_effect(s)]
        if not still:
            return False
        ended = max(s.ended for s in still)
        if action.kind == "type" or any(map(self._may_be_out, still)):
            self._wait_for_picture(action)  # another way might write or send it a second time
        elif self._now() < ended + self.options.proof - 0.002:
            self._wait_for_effect(action, ended, turn)
        else:
            self._changed_nothing(action, turn)
        return True

    def _changed_nothing(self, action: m.Action, turn: Turn) -> None:
        """Has the model take another way. :class:`~maximus_server.stuck.Stuck` does it."""
        raise NotImplementedError

    def _wait_for_picture(self, action: m.Action) -> None:
        """The model cannot see yet that a step is done. It is asked again later, but not for ever."""
        self._blind += 1
        self._briefing.note(f"not sent again: {describe(action)} is done, but no picture shows it yet.")
        if self._blind > self.options.max_model_errors:
            text = "I cannot see whether it worked. Please have a look."
            self._give_up(text, self.runtime.publish, rule="unseen")

    # ---- steps that wait, or are left out ----------------------------------------------------

    def _overtaken(self, action: m.Action) -> bool:
        """Whether the person said more since the model was asked, in whatever language."""
        if self.task is None:
            return False
        if not self._way_out.allows(action):
            return True
        return not self._briefing.was_told_all(self._transcript, self.task.utterances)

    def _too_early(self, action: m.Action, turn: Turn) -> bool:
        """Whether the model may only complete a text that its picture shows a part of.

        What follows such a text in the same answer waits too: Return would send what is there. It may type
        into the same field twice in one answer, or after it has done something else.
        """
        if action.draws or self._older_runs():
            return False
        if action.kind == "type" and all(wrote.target == action.target for wrote in turn.wrote):
            since = self._now() - self.options.proof + 0.002  # no picture may ever come
            typed = (s for s in self._mine() if s.id in turn.unseen and s.action.kind == "type")
            # If a picture shows it by now, this answer is from before that one, however slow it was.
            fresh = [s.action for s in typed if self._runs(s) or s.ended > since or self._shows(s)]
            # The same text again is no rest of it. Only that is left out then, by :meth:`_repeats`.
            whole = any(is_again(action, earlier) for earlier in fresh)
            into_it = any(earlier.target == action.target for earlier in fresh)
            turn.unread = turn.unread or (into_it and not whole)
        if not turn.unread:
            return False
        turn.held += 1
        self._blind = max(1, self._blind)  # with the same picture, it would only write the same again
        self._go_on = True
        self._briefing.note(
            f"not sent yet: {describe(action)}. The picture did not show yet what was typed before. "
            "Look at the newest one, and write what is still missing."
        )
        return True

    def _hold_doubtful(self, action: m.Action) -> bool:
        """Leaves a step to the model once more, if the person perhaps said not to do it."""
        if not self._gate.doubts(action, self._refused_verbs()):
            return False
        self.counters["held_doubtful"] += 1
        self._briefing.note(
            f"not sent yet: {describe(action)}. The person may have said not to. Read their words again. "
            "Write the step again only if they want it. Ask if you are not sure."
        )
        self._go_on = True
        return True

    def _block(self, action: m.Action, reason: str, why: str) -> None:
        self.counters["blocked"] += 1
        self.counters[f"blocked_{reason}"] += 1
        self._told_no = reason in ("forbidden", "refused")
        self._gate.turned_down(action)
        self._briefing.note(f"not done: {describe(action)}: {why}.")

    def _drop_queue(self, why: str = "more was said") -> None:
        dropped, self._gate.queue = self._gate.queue, []
        for action, _ in dropped:
            self._briefing.note(f"not sent, because {why}: {describe(action)}.")
        if dropped:
            self._not_done()

    def _keep_named(self, turn: Turn) -> None:
        """Drops the waiting steps that the model did not name again after it had read newer words."""
        dropped = [
            action
            for action, _ in self._gate.queue
            if any(action is old for old in turn.queued) and not any(is_again(action, a) for a in turn.again)
        ]
        self._gate.queue = [q for q in self._gate.queue if not any(q[0] is action for action in dropped)]
        for action in dropped:
            self._briefing.note(f"not sent, because more was said: {describe(action)}.")
        if dropped:
            self._not_done()

    def _not_done(self) -> None:
        """A step was left out, so an end that counted on it no longer holds."""
        if self._finishing is not None or self._was_done is not None:
            self._finishing = self._was_done = None
            self._go_on = True
