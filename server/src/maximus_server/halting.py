"""What happens after a "stop", a "never mind" or the like.

Two questions, with two answers. Nothing may go on meanwhile, so the device drops every step that it has not
finished, in the same moment, and no model is asked about that. What the person meant is the model's to say:
that they give the request up, that they want something else now, or that they spoke to somebody else. If it
goes on with a step, it is asked once whether that is really wanted.
"""

from __future__ import annotations

from . import messages as m
from .asking import asks_for_something
from .runtime import Publish
from .state import Turn
from .tasks import describe
from .watching import Watcher

HALTED = (
    "The person's last words stopped everything at once. Steps that had not run are dropped. Decide what "
    "they want. If they give up the request, answer done and nothing else. If they want something else, go "
    "on with that. If they spoke to somebody else, answer ignore."
)
GAVE_UP = "The person gave up the earlier request."


class Halting(Watcher):
    """See the module text."""

    @property
    def _halted(self) -> bool:
        """The person stopped everything, and the model has not said yet what they meant."""
        return self._halted_by is not None

    @property
    def _rests(self) -> bool:
        """What they meant is worth a question also while they use the computer, but only one."""
        return super()._rests and not (self._halted and not self._halt_read)

    @property
    def _gave_up(self) -> bool:
        """Nothing but noises came after the stop. Otherwise the model answers what came after it."""
        if self.task is None or self._halted_by not in self.task.utterances:
            return self._halted
        names = self.task.utterances
        later = names[names.index(self._halted_by) + 1 :]
        return not any(asks_for_something(self._transcript.text(name)) for name in later)

    def _halt(self, utterance: str) -> None:
        """Has the device drop what it has not finished. It stays open until the model has answered.

        If a sentence broke off just before that, nobody knows its end, and it must not become a request now.
        """
        for name in self._way_out.only_made_up_by(utterance) - {utterance}:
            if self.task is not None and name in self.task.utterances:
                self._leave_unheard(name)
        self._watch = None
        self._raise_rev("halted", HALTED)
        self._halted_by, self._first_after_halt, self._halt_read = utterance, None, False

    def _propose(self, action: m.Action, turn: Turn, publish: Publish) -> None:
        if self._halted and self._paused:
            self._halt_read = True  # it is asked again once they rest
            if self._first_after_halt is None and not action.draws:
                self._hold_first(action)
        super()._propose(action, turn, publish)

    def _hold_doubtful(self, action: m.Action) -> bool:
        """The steps of the first answer after it wait for the next one, so that a slip does nothing."""
        if super()._hold_doubtful(action):
            return True
        if not self._halted or action.draws:
            return False
        first = self._first_after_halt
        if first is not None and first is not self._turn:
            self._halted_by = None  # the model has read it twice, and wants to go on
            return False
        self._hold_first(action)
        self._go_on = True
        return True

    def _hold_first(self, action: m.Action) -> None:
        self._first_after_halt = self._turn
        self.counters["held_after_halt"] += 1
        self._briefing.note(
            f"not sent yet: {describe(action)}. The person has just stopped everything. Read their last "
            "words again. Write the step again only if they want it."
        )

    def _drop_request(self) -> None:
        """Forgets the request. :class:`~maximus_server.session.LiveSession` does it."""
        raise NotImplementedError

    def _leave_out(self, utterance: str) -> None:
        if utterance == self._halted_by:
            self._halted_by = None  # it was for somebody else
        super()._leave_out(utterance)

    def _take_done(self, reply: m.Reply) -> None:
        """Nobody checks whether something that was given up has worked."""
        new = self.task is not None and self._briefing.has_new_text(self._transcript, self.task.utterances)
        if new or not self._gave_up:
            super()._take_done(reply)
            return
        self._end_given_up(reply)

    def _go_on_without(self, done: m.Reply | None) -> None:
        if done is not None and self._gave_up:
            self._end_given_up(done)  # what was said after the stop was for somebody else
            return
        super()._go_on_without(done)

    def _end_given_up(self, reply: m.Reply) -> None:
        if reply.shown:
            self._say(reply, self.runtime.publish, last=True)
        self._abandon()
        self._answer_asks()

    def _fail(self, text: str, publish: Publish, *, about_step: bool = False, rule: str = "other") -> None:
        """If no model can say what was meant, then the request is over, and that needs no word."""
        if self._gave_up and rule == "no_model" and not self._speaking:
            self._abandon()
            self._answer_asks()
            return
        super()._fail(text, publish, about_step=about_step, rule=rule)

    def _start_clean(self) -> None:
        super()._start_clean()
        self._halted_by = None

    def _abandon(self) -> None:
        if self.task is None:
            return
        self.log.add("abandoned", self.task.id, self.task.rev)
        cut = [name for name in self.task.utterances if self._way_out.was_cut(name)]
        self._refuse_the_rest()
        self._dismiss()
        self._drop_request()
        for name in cut:
            self._unlearn(name)
        self._briefing.note(GAVE_UP)
