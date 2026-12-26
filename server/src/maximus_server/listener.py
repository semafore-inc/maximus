"""What counts as the person's next words, once the end of a sentence went missing.

Only finished words that ask for something let the work go on. A noise does not, nor a plain yes, nor a word
that nobody can place: then the person is asked to say it again. Neither does the beginning of a sentence:
its end may get lost too, or turn it into a "Thank you." that nobody said.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from . import messages as m
from .announcer import short_title
from .asking import adds_nothing, asks_for_something, only_warns, says_the_same
from .hearing import Relation, Utterance, is_side_talk
from .joining import Joined, Part
from .noises import says_nothing_yet
from .refusals import is_no, is_yes, named_verbs, negated_verbs
from .results import Results
from .rules import has_negation, plain
from .tasks import describe

LOST = (
    "The end of an earlier sentence was lost, so all of it is left out here. Do nothing because of it. "
    "If the words after it make no sense alone, or only say no or wait, do nothing, or ask."
)
#: While somebody speaks, the device waits 0.4 s with an edit. The rest is for the way there and back.
NOT_BEGUN = 0.6
UNHEARD = "I did not hear all of that. Please say it again."
#: All of a request is read again with every step and every change, on the event loop that everybody shares.
#: This is more than 15 minutes of speech without a pause.
MAX_REQUEST_CHARS = 16_000
TOO_MUCH = "That is too much for one request, so I have stopped. Please ask for one thing at a time."


class Listener(Results):
    """The part of a session that tells next words from noises, and from words that Stop has ended."""

    _others: Mapping[str, float] = MappingProxyType({})  # unfinished talk with somebody else, like ``_open``
    _whole: tuple[str, float] = ("", -1.0)  # the same for the last one that was heard to its end

    _too_much: frozenset[str] = frozenset()  # utterances that made a request too long, and may still go on
    _answered: str | None = None  # the cut sentence that the newest one answers our question about

    def sound_began(self, source: str, number: int, *, ago: float = 0.0) -> None:
        """Somebody begins to speak into the microphone. The first word comes later, as a :class:`Part`."""
        self._leftovers.begins(f"{source}-{number}", self._now() - ago)

    def _overflows(self, update: m.WordUpdate) -> bool:
        """Whether the request gets too long with these words. Then it ends, and what follows is ignored.

        To leave out only some of the words could leave out a "don't".
        """
        name, task = update.utterance, self.task
        if name not in self._too_much:
            others = {*task.utterances, *task.noes} - {name} if task is not None else set[str]()
            known = sum(len(text) for _, text in self._transcript.texts(others))
            if task is None or known + len(update.text) <= MAX_REQUEST_CHARS:
                return False
            self.counters["too_much"] += 1
            self._too_much = self._too_much | {name}
            self._say(m.Reply(TOO_MUCH), self.runtime.publish, last=True)
            self._announce(state="failed")
            self._end_task("failed")
        self._old_noes = self._old_noes | negated_verbs(update.text)
        if update.final:
            self._too_much = self._too_much - {name}
            self._asks.finished(name)
            self._asks.leave_out(name)
            self._answer_asks()
        return True

    def _is_left_over(self, name: str, text: str, *, old: bool = False) -> bool:
        """Whether this was being said when the person pressed Stop. Only a "no" in it still counts."""
        if not self._leftovers.is_one(name, self._now(), old=old):
            return False
        self.counters["words_ignored"] += 1
        self._old_noes = self._old_noes | negated_verbs(text)
        return True

    def _keep_late_no(self, part: Part) -> None:
        """A sentence that is over got its own end now. It asks for nothing, but it may say what not to do."""
        if part.state == "final" and self._speech.is_late(part):
            self._old_noes = self._old_noes | negated_verbs(part.text)

    def _goes_on(self, joined: Joined, own: str) -> None:
        """Speech that was cut off goes on. The device may have taken that for new speech.

        ``own`` is the name of the new part by itself. It may have a number already.
        """
        if joined.again is not None:
            self._asks.inherit(joined.again, joined.update.utterance)
        elif own != joined.update.utterance and self._asks.knows(own):
            self._asks.inherit(own, joined.update.utterance)
        elif joined.goes_on:
            self._asks.goes_on(joined.update.utterance, self._now())

    def _starts_anew(self, name: str, part: Part | None, text: str) -> None:
        """Once the person was asked, the first real words are an answer, and no rest of the cut sentence.

        Unless they come at once. Then only the same sentence, said again from its first word, is one.
        """
        if self._speech.says_again(part, text):
            self._speech.leave_out(part)
            cut = self._speech.name
            self._leave_cut_words()
            self._answered = cut
            return
        if not self._speech.waits or not plain(text) or not self._speech.answered(self._now()):
            return
        if part is None or not self._speech.goes_on_in(part):
            cut = self._speech.name
            self._leave_cut_words()
            self._answered = cut

    def _leave_lost(self, name: str) -> str | None:
        """Leaves out every open sentence that lost its end, but not ``name``. Returns the newest one instead,
        if nothing else is being joined: the next words may be the rest of it.
        """
        lost = [n for n in self._open if n != name and self._way_out.misses(n) and not self._speech.holds(n)]
        newest = lost.pop() if lost and self._speech.name is None else None
        for other in lost:
            self._shut(other)
            self._old_noes = self._old_noes | named_verbs(self._transcript.text(other))
            self._leave_unheard(other)
        return newest

    def _leave_cut_words(self) -> None:
        """Takes words that were never finished out of the request."""
        name, self._answered = self._speech.name, None
        self._shut(name)
        # Whoever wants that has to ask for it again, in whole.
        self._old_noes = self._old_noes | named_verbs(self._speech.text)
        self._speech.give_up()
        if name is not None and self.task is not None and name in self.task.utterances:
            self._leave_unheard(name)
        else:
            self._drop_queue()  # what waited for the end of those words may have come from them

    def _leave_unheard(self, name: str) -> None:
        """The work goes on without this sentence, and nobody shows or reads a word of it any more."""
        if self.task is None:
            return
        rest = tuple(u for u in self.task.utterances if u != name)
        self.task = replace(self.task, utterances=rest)
        self.task = replace(self.task, title=short_title(self._request()), named=False)
        self._unlearn(name)
        self._briefing.note(LOST)

    def _not_whole(self) -> tuple[str, ...]:
        """The sentences of this request that nobody heard to their end."""
        names = self.task.utterances if self.task is not None else ()
        heard = {name: self._transcript.get(name) for name in names}
        return tuple(name for name, said in heard.items() if said is None or not said.final)

    def _known_words(self, part: Part | None, update: m.WordUpdate) -> str | None:
        """What is known of these words, if they come after an end that is missing. ``None`` if they do not.

        Only what is new is judged. Together with the words before the cut, a noise looks like a request.
        """
        known = self._speech.own_words(part) if part is not None else None
        if known is None and self._way_out.misses(update.utterance):
            known = self._transcript.text(update.utterance)
        waits = self._speech.cut and not self._speech.answered(self._now())
        if known is None and (waits or self._way_out.needs_words(update.utterance)):
            known = ""
        return known

    def _only_warns(self, part: Part | None, update: m.WordUpdate) -> bool:
        """Whether a sentence ends that may only stop the work. It counts at once, but like a cut one."""
        known = self._known_words(part, update) if update.final and self.task is not None else None
        return known is not None and only_warns(known, update.text)

    def _is_noise(self, part: Part | None, update: m.WordUpdate) -> bool:
        """Whether this adds nothing to words whose end is missing. Then it is like an empty update."""
        known = self._known_words(part, update)
        if known is None and self.task is None and self._asks.has_open_end:
            # The question ran out. Nothing is held, and the model has forgotten the words that were cut off.
            return says_nothing_yet(update.text, final=True)
        return known is not None and adds_nothing(known, update.text, final=update.final)

    def _says_more(self, update: m.WordUpdate, before: Utterance | None) -> bool:
        """Whether an update holds words, and new ones if these were cut off."""
        words = plain(update.text)
        if not words:
            # A noise, or an update that says nothing about words we know.
            return before is None and not self._asks.knows(update.utterance)
        same = before is not None and plain(before.text) == words
        return update.final or not same or not self._way_out.misses(update.utterance)

    def _hear(
        self,
        update: m.WordUpdate,
        before: Utterance | None,
        new: str | None,
        *,
        ours: bool,
        typed: bool = False,
    ) -> None:
        """Decides whether these are the person's next words. ``new`` is the part that is new, if known."""
        said = new if new is not None else update.text
        if new is not None and is_side_talk(new):
            return
        if before is None:
            self._began = (update.utterance, self._last_words)
        # A sentence that ends with the words we know says nothing new. That only makes up for its own end.
        same = before is not None and says_the_same(before.text, update.text)
        if not same:
            self._way_out.sounds(update.utterance)
        ends = update.final and new is None and same and self._way_out.misses(update.utterance)
        if not ends and not asks_for_something(said, typed=typed):
            return
        self._notice_silence(update.utterance)
        if not update.final:  # its end may go missing too, or be nothing but a "Thank you."
            self._way_out.goes_on(update.utterance, ours=ours)
            return
        cut, self._answered = self._answered, None
        if cut is not None and not self._asks.knows(update.utterance) and not self._asks.is_closed(cut):
            self._asks.inherit(cut, update.utterance)  # the device took the answer for the same speech
        grew = before is None or plain(update.text).startswith(plain(before.text))
        replaced = not grew and self._way_out.misses(update.utterance)
        self._hear_more(update.utterance, ours=ours, new=not same)
        if replaced and self.task is not None and update.utterance in self.task.utterances:
            self._unlearn(update.utterance)  # other words came in its place
        if ours and self._began[0] == update.utterance:
            self._whole = self._began

    def _take_back_at_once(self, relation: Relation, text: str, before: str) -> None:
        """Takes back what the device has not begun, if the newest words may mean that it should not.

        It holds an edit for a moment while somebody speaks. The end of the sentence would come too late.
        Only the rules for corrections and for "do not" count here, and they know English.
        """
        task = self.task
        if task is None or relation in (Relation.ASIDE, Relation.SAME):
            return
        out = [s for s in self._mine() if s.rev == task.rev and self._runs(s) and not s.action.draws]
        if relation is not Relation.HOLD:
            # A "don't" may be about what comes next, so it does not break off a text that is typed.
            new_no = has_negation(text) and not has_negation(before)
            out = [s for s in out if self._now() - s.sent < NOT_BEGUN] if new_no else []
        if out:
            self.counters["taken_back_at_once"] += 1
            waits = [describe(s.action) for s in out if self._now() - s.sent < NOT_BEGUN]
            began = [describe(s.action) for s in out if self._now() - s.sent >= NOT_BEGUN]
            # The model knows "not sent": it did not happen, and is written again if it still holds.
            notes = [f"not sent, because more was said: {', '.join(waits)}."] if waits else []
            if began:
                notes.append(f"broken off, because more was said: {', '.join(began)}. Look how far it came.")
            self._raise_rev("halted", "\n".join(notes))

    def _notice_silence(self, utterance: str) -> None:
        """An end may be missing that nobody has noticed yet."""
        for name, at in self._open.items():
            if name != utterance and self._last_words - at >= self.options.silence - 0.002:
                self._way_out.cut(name)

    def _notice_long_silence(self) -> None:
        """The same when nobody speaks: sentences that have been open for too long lost their end."""
        # An "um" may be among the others. It adds nothing to a hold.
        for name in self._long_silent(others=not self._way_out.held):
            self._way_out.cut(name)

    def _long_silent(self, *, others: bool = True) -> list[str]:
        """Sentences without an end that have long not grown. A whole one since makes up for others."""
        since = self._now() - self.options.silence + 0.002
        rest = {name: at for name, at in self._others.items() if others and at >= self._whole[1]}
        found = [name for name, at in [*self._open.items(), *rest.items()] if at <= since]
        return [name for name in found if (said := self._transcript.get(name)) is None or not said.aside]

    def _notice_own_silence(self, name: str | None) -> None:
        """The same for a sentence that goes on now. What comes so late may be the end of something else."""
        if name in self._open and self._now() - self._open[name] >= self.options.silence - 0.002:
            self._way_out.cut(name)

    def _hear_more(self, utterance: str, *, ours: bool, new: bool) -> None:
        """Words that are finished make up for an end that is missing."""
        waited = self._way_out.held
        self._way_out.heard(utterance, ours=ours, new=new)
        answered = waited and not self._way_out.held and not self._question
        if answered and self.task is not None and self.task.state == "asking":
            self.task = replace(self.task, state="listening")
            self._go_on = True  # perhaps with nothing but the end of words that the model knows

    def _hear_yes(self, update: m.WordUpdate) -> None:
        """Finished words can take back a "no". A yes only does if that is what the model asked about."""
        self._gate.heard(update.utterance, update.text, question=self._question)
        if self._question and is_yes(update.text, asked=True):
            self._yeses = {**self._yeses, update.utterance: self._question}
        elif self._question and is_no(update.text):
            self._answered_no = {**self._answered_no, update.utterance: self._question}
        self._question = ""

    def _skip_noise(self, name: str, said: str, *, final: bool) -> None:
        """A noise after words whose end is missing. It only uses up its own number.

        While it goes on, it may still become words. If it ends blank, those may have been lost. If it is
        nothing that we know, the person may have wanted something, and is asked once more.
        """
        if final and not plain(said) and name in self._others:
            self._end_speech(name)
            return
        others = {other: at for other, at in self._others.items() if other != name}
        self._others = others if final else {**others, name: self._now()}
        if self._is_unclear(said, final=final):
            self._ask_about(name)
            return
        self._asks.noise(name, self._now(), final=final)
        self._answer_asks()

    def _is_unclear(self, said: str, *, final: bool) -> bool:
        """Whether somebody said something that is no noise we know, while the work waits for their words."""
        held = self.task is not None and self._way_out.held
        return final and held and bool(plain(said)) and not says_nothing_yet(said, final=True)

    def _ask_about(self, name: str) -> None:
        """Asks to say it again, under the number of these words if they have one of their own."""
        self._asks.unclear(name)
        if self._speech.cut:
            self._speech.asked(self._now())
        self._announce(state="asking")
        self._say(m.Reply(UNHEARD), self.runtime.publish)

    def _said_since(self, name: str) -> bool:
        """Whether a whole sentence for us began after the last words of this one.

        If this one was cut off before that, the sentence must have made up for it.
        """
        whole, began = self._whole
        if name not in self._open or name == whole or began <= self._open[name]:
            return False
        if self._way_out.misses(name) and not self._way_out.has_made_up(whole, name):
            return False
        mine = self.task.utterances if self.task is not None else ()
        return name not in mine or whole in mine

    def _end_speech(self, name: str) -> None:
        """This speech is over, but not finished. :class:`~maximus_server.session.LiveSession` handles it."""
        raise NotImplementedError
