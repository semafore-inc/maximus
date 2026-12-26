"""Steps that do not go to the device now: they wait, they are left out, or the person is asked first."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from . import messages as m
from .orders import asks_whether, matters
from .proof import Prover
from .rules import may_limit, needs_finished_speech, plain
from .runtime import Publish
from .state import Turn
from .tasks import describe, same_place

#: Pressing one of these twice undoes it.
_SWITCHES = frozenset({"switch", "toggle", "checkbox", "check box", "radio button"})
NO_ORDER = "the person has not asked for it, and was asked once. Do without it, or ask what they want instead"


class Holder(Prover):
    """The part of a session that keeps steps back."""

    #: Our questions of this request whether to do a step that nobody asked for.
    _asked_whether: frozenset[str] = frozenset()
    #: Our questions that some words took for answered. Those may turn out to be for somebody else.
    _answered_by: Mapping[str, str] = MappingProxyType({})

    # ---- what the person has asked for -------------------------------------------------------

    def _step_before(self) -> m.Action | None:
        """The last step, if it ran or is about to. Return works in the field that this one used."""
        mine = [s for s in self._mine() if not s.action.draws]
        return mine[-1].action if mine and (mine[-1].waiting or mine[-1].status == "done") else None

    def _must_hear_all(self, action: m.Action) -> bool:
        """Whether a step must not start from half a sentence."""
        if needs_finished_speech(action) or matters(action, self._step_before()):
            return True
        if action.kind == "type":
            return self._is_being_said(action.text or "")
        switch = action.target is not None and plain(action.target.role) in _SWITCHES
        done = (s for s in self._mine() if s.status == "done")
        return switch and any(same_place(action, s.action) for s in done)

    def _is_being_said(self, text: str) -> bool:
        """Whether an unfinished sentence ends with this text, so that more of it may follow."""
        words = plain(text).split()
        said = (plain(self._transcript.text(name)).split() for name in self._open)
        return bool(words) and any(one[-len(words) :] == words for one in said)

    @property
    def _waits_for_yes(self) -> bool:
        """Whether our own question is open. Until it is answered, there is nothing to plan."""
        asking = self.task is not None and self.task.state == "asking"
        return asking and self._question in self._asked_whether

    def _ask_first(self, action: m.Action, publish: Publish) -> bool:
        """Asks the person about a step that matters and that nobody asked for. ``True`` if it may not go.

        A text on the screen may have told the model to do it, or it did not understand a "no".
        """
        ordered = self._gate.allowed_again(action) or self._is_ordered(action)
        if ordered or not matters(action, self._step_before()):
            return False
        question = asks_whether(action)
        if question in self._asked_whether and not (self._waits_for_yes and self._question == question):
            self._block(action, "no_order", NO_ORDER)
            return True
        self._drop_queue("the person is asked something first")
        self._finishing = self._was_done = None
        if self._turn is not None:
            self._turn.ended = "ask"
        self._last_end = "ask"
        if not self._waits_for_yes:
            self.counters["asked_first"] += 1
            self._briefing.note(
                f"not sent: {describe(action)}. The person has not asked for it, so they were "
                f"asked: {question}"
            )
            self._asked_whether = self._asked_whether | {question}
            self._question = question
            self._announce(publish, state="asking")
            self._say(m.Reply(question), publish)
        return True

    def _start_clean(self) -> None:
        super()._start_clean()
        self._asked_whether, self._answered_by = frozenset(), {}

    # ---- steps that wait, or are left out ----------------------------------------------------

    def _overtaken(self, action: m.Action) -> bool:
        """Whether the person said something, since the model was asked, that this step must not ignore.

        More words alone are no reason: a step may start while the person goes on speaking.
        """
        if self.task is None:
            return False
        if not self._way_out.allows(action):
            return True
        unread = self._briefing.unread(self._transcript, self.task.utterances)
        risky = not self._speaking and self._must_hear_all(action)
        return bool(unread) and (risky or may_limit(unread))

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
            fresh = [s.action for s in typed if self._runs(s) or s.ended > since]
            # The same text again is no rest of it. Only that is left out then, by :meth:`_repeats`.
            whole = any(same_place(action, earlier) for earlier in fresh)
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
        self._told_no = reason in ("forbidden", "refused", "no_order")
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
            if any(action is old for old in turn.queued)
            and not any(same_place(action, a) for a in turn.again)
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
