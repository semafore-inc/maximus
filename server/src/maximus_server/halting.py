"""What happens after a "stop", a "never mind" or the like.

Two questions, with two answers. Nothing may go on meanwhile, so the device drops every step that it has not
finished, in the same moment, and no model is asked about that. What the person meant is the model's to say:
that they give the request up, that they want something else now, or that they spoke to somebody else.

Until then, everything that can go wrong leaves the work stopped. A step runs again only if

- the model wrote it in two answers that had read the stop, and
- something speaks for it besides these steps: an earlier answer said what the stop meant, or the person has
  said something else or yes since.

Without that, the person is asked one short question. If nothing comes of it all, the request is over soon.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, replace

from . import messages as m
from .asking import asks_for_something
from .lines import Line
from .rules import plain
from .runtime import Publish
from .state import Turn
from .tasks import describe
from .watching import Watcher

HALTED = (
    "The person's last words stopped everything at once. Steps that had not run are dropped, and none runs "
    "before you have said what these words meant. If they give up the request, answer done and nothing else. "
    "If they spoke to somebody else, answer ignore. If they want something else, or something on the screen, "
    "answer change with it."
)
GAVE_UP = "The person gave up the earlier request."
SHALL_I_GO_ON = "I have stopped. Shall I go on?"
#: Why a request ends that says nothing if the person had given it up.
_NOTHING_CAME = frozenset({"no_model", "no_answer"})


@dataclass(frozen=True)
class Halt:
    """A "stop" that nobody has taken back yet."""

    by: str  #: The utterance.
    before: frozenset[str]  #: The utterances of the request up to it.
    answers: bool = False  #: It repeats words of our question, as "cancel" does after "Save it or cancel?".
    first: Turn | None = None  #: The first answer since that has a step. That step was held.
    meant_in: Turn | None = None  #: The answer that said what the stop meant.
    is_told: bool = False  #: Has the model said that, and nothing was held since?
    asked: bool = False  #: The person was asked whether to go on.
    read_busy: bool = False  #: The model has answered while the person used the computer.


class Halting(Watcher):
    """See the module text."""

    _halt: Halt | None = None
    _halt_timer: asyncio.TimerHandle | None = None
    _offered: str | None = None  # the utterance that repeats words of our question

    @property
    def _rests(self) -> bool:
        """What they meant is worth a question also while they use the computer, but only one."""
        return super()._rests and (self._halt is None or self._halt.read_busy)

    def _wants_since(self, halt: Halt) -> list[str]:
        """What the person has said since the stop that asks for something, or a yes to our question."""
        names = self.task.utterances if self.task is not None else ()
        later = [name for name in names if name not in halt.before]
        return [n for n in later if n in self._yeses or asks_for_something(self._transcript.text(n))]

    @property
    def _gave_up(self) -> bool:
        """Whether nothing but the stop is left to be done, as far as anybody knows."""
        halt = self._halt
        return halt is not None and not halt.is_told and not self._wants_since(halt)

    # ---- the person ------------------------------------------------------------------------------

    def _hear_yes(self, update: m.WordUpdate) -> None:
        said = set(plain(update.text).split())
        if said and said <= set(plain(self._question).split()):
            self._offered = update.utterance
        super()._hear_yes(update)

    def _stop_all(self, utterance: str) -> None:
        """Has the device drop what it has not finished. It stays stopped until the model has answered.

        If a sentence broke off just before that, nobody knows its end, and it must not become a request now.
        """
        for name in self._way_out.only_made_up_by(utterance) - {utterance}:
            if self.task is not None and name in self.task.utterances:
                self._leave_unheard(name)
        self._watch = None
        if self.task is not None:
            before = frozenset({*self.task.utterances, utterance})
            self._halt = Halt(utterance, before, answers=self._offered == utterance)
            if self.task.state == "asking" and not self._way_out.closed:
                self.task = replace(self.task, state="working")  # that question is answered
        self._errors = 0
        self._raise_rev("halted", HALTED)
        self._limit_halt(self.options.halted)

    # ---- the model -------------------------------------------------------------------------------

    def _propose(self, action: m.Action, turn: Turn, publish: Publish) -> None:
        if self._halt is not None and self._paused:
            self._halt = replace(self._halt, read_busy=True)  # it is asked again once they rest
            if self._halt.first is None and not action.draws:
                self._hold_after(self._halt, action)
        super()._propose(action, turn, publish)

    def _hold_doubtful(self, action: m.Action) -> bool:
        if super()._hold_doubtful(action):
            return True
        halt = self._halt
        if halt is None or action.draws:
            return False
        first, turn = halt.first, self._turn
        if first is None or turn is None or first is turn:
            self._hold_after(halt, action)
            return True
        since = self._wants_since(halt)
        told = halt.answers or (halt.meant_in is not None and halt.meant_in is not turn)
        if told or any(name in first.read or name in self._yeses for name in since):
            self._halt = None  # it is wanted
            self._limit_halt(None)
            return False
        if since:
            self._hold_after(halt, action)  # the first answer did not know these words
        elif halt.asked:
            self._end_quietly()  # once is enough
        else:
            self._ask_to_go_on(halt)
        return True

    def _hold_after(self, halt: Halt, action: m.Action) -> None:
        """Keeps back a step, and has the model think again."""
        self.counters["held_after_halt"] += 1
        words = json.dumps(self._transcript.text(halt.by), ensure_ascii=False)
        why = f"not sent yet: {describe(action)}. The person has just stopped everything with {words}. "
        if halt.meant_in is None and not halt.answers:
            why += HALTED.partition(". ")[2].partition(". ")[2]
        else:
            why += "If that may mean that they give up, answer done and nothing else. If not, write it again."
        self._briefing.note(why)
        self._halt = replace(halt, first=self._turn, is_told=False)
        self._go_on = True
        if halt.meant_in is None:
            self._limit_halt(self.options.halted)

    def _ask_to_go_on(self, halt: Halt) -> None:
        """The model has read the stop twice and goes on as if it had not. So the person decides."""
        self.counters["missed_halt"] += 1
        self._halt = replace(halt, asked=True)
        self._pause(SHALL_I_GO_ON, self.runtime.publish)
        self._limit_halt(self.options.halted_ask)

    def _say_or_end(self, line: Line, turn: Turn, publish: Publish) -> None:
        if line.verb == "change":
            self._is_told()
        super()._say_or_end(line, turn, publish)

    def _is_told(self) -> None:
        """The model says that the stop did not end the request. It has all the time again that it needs."""
        if self._halt is not None:
            self._halt = replace(self._halt, meant_in=self._turn, is_told=True)
            self._limit_halt(None)

    def _leave_out(self, utterance: str) -> None:
        if self._halt is not None and utterance == self._halt.by:
            self._is_told()  # it was for somebody else
        super()._leave_out(utterance)

    # ---- the end ---------------------------------------------------------------------------------

    def _limit_halt(self, delay: float | None) -> None:
        """Sets how long the work may stay stopped before the request is over."""
        if self._halt_timer is not None:
            self._halt_timer.cancel()
        self._halt_timer = None
        if delay is not None:
            self._halt_timer = asyncio.get_running_loop().call_later(delay, self._halt_runs_out)

    def _limit_again(self) -> None:
        """The same after a lost connection, which ends every timer."""
        if self._halt is not None and not self._halt.is_told:
            self._limit_halt(self.options.halted)

    def _halt_runs_out(self) -> None:
        self._halt_timer = None
        halt, task = self._halt, self.task
        if halt is None or task is None:
            return
        asks = task.state == "asking" and bool(self._question)
        if asks and self._question != SHALL_I_GO_ON:
            return  # the model has asked something else, and that gets the usual time
        # What has just been said may change it, and a step that may have run is still to be told.
        if self._speaking or self._older_runs() or self._wants_since(halt):
            self._limit_halt(self.options.halted)
            return
        self.counters["halt_ran_out"] += 1
        self._end_quietly()

    def _stop_timers(self) -> None:
        super()._stop_timers()
        self._limit_halt(None)

    def _drop_request(self) -> None:
        """Forgets the request. :class:`~maximus_server.session.LiveSession` does it."""
        raise NotImplementedError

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
        self._end_quietly()

    def _end_quietly(self) -> None:
        self._abandon()
        self._answer_asks()

    def _give_up(self, text: str, publish: Publish, *, about_step: bool = True, rule: str = "other") -> None:
        if not self._ends_without_a_word(rule):
            super()._give_up(text, publish, about_step=about_step, rule=rule)

    def _fail(self, text: str, publish: Publish, *, about_step: bool = False, rule: str = "other") -> None:
        if not self._ends_without_a_word(rule):
            super()._fail(text, publish, about_step=about_step, rule=rule)

    def _ends_without_a_word(self, rule: str) -> bool:
        """If no model can say what was meant, then the request is over, and that needs no word.

        One that only waits may be right: the person may go on. So that gets the rest of its time.
        """
        if self._speaking or rule not in _NOTHING_CAME or not self._gave_up:
            return False
        if rule == "no_model" or self._halt_timer is None:
            self._end_quietly()
        return True

    def _start_clean(self) -> None:
        super()._start_clean()
        self._halt = self._offered = None
        self._limit_halt(None)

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
