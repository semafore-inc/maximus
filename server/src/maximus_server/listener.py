"""What counts as the person's next words, once the end of a sentence went missing.

Only finished words that say something new let the work go on. A noise does not, and neither does the
beginning of a sentence: its end may get lost too, or turn it into a "Thank you." that nobody said.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from . import messages as m
from .hearing import Utterance, is_side_talk
from .joining import Part
from .noises import adds_nothing, says_nothing_yet, says_the_same
from .refusals import is_no, is_yes, negated_verbs
from .rules import plain
from .work import Worker


class Listener(Worker):
    """The part of a session that tells next words from noises, and from words that Stop has ended."""

    _others: Mapping[str, float] = MappingProxyType({})  # unfinished talk with somebody else, like ``_open``
    _began: tuple[str, float] = ("", -1.0)  # the newest sentence, and when its first word came
    _whole: tuple[str, float] = ("", -1.0)  # the same for the last one that was heard to its end

    def sound_began(self, source: str, number: int, *, ago: float = 0.0) -> None:
        """Somebody begins to speak into the microphone. The first word comes later, as a :class:`Part`."""
        self._leftovers.begins(f"{source}-{number}", self._now() - ago)

    def _is_left_over(self, name: str, text: str, *, old: bool = False) -> bool:
        """Whether this was being said when the person pressed Stop. Only a "no" in it still counts."""
        if not self._leftovers.is_one(name, self._now(), old=old):
            return False
        self.counters["words_ignored"] += 1
        self._old_noes = self._old_noes | negated_verbs(text)
        return True

    def _is_noise(self, part: Part | None, update: m.WordUpdate) -> bool:
        """Whether this adds nothing to words whose end is missing. Then it counts as an update without words.

        Only what is new is judged. Together with the words before the cut, a noise looks like a request.
        """
        known = self._speech.own_words(part) if part is not None else None
        if known is None and self._way_out.misses(update.utterance):
            known = self._transcript.text(update.utterance)
        # Without work, nothing is held. But the model still knows the words that were cut off.
        left = self.task is None and self._asks.has_open_end
        if known is None and (self._speech.cut or left or self._way_out.needs_words(update.utterance)):
            known = ""
        return known is not None and adds_nothing(known, update.text, final=update.final)

    def _says_more(self, update: m.WordUpdate, before: Utterance | None) -> bool:
        """Whether an update holds words, and new ones if these were cut off."""
        words = plain(update.text)
        if not words:
            # A noise, or an update that says nothing about words we know.
            return before is None and not self._asks.knows(update.utterance)
        same = before is not None and plain(before.text) == words
        return update.final or not same or not self._way_out.misses(update.utterance)

    def _hear(self, update: m.WordUpdate, before: Utterance | None, new: str | None, *, ours: bool) -> None:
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
        if not ends and says_nothing_yet(said, final=update.final):
            return
        self._notice_silence(update.utterance)
        if not update.final:  # its end may go missing too, or be nothing but a "Thank you."
            self._way_out.goes_on(update.utterance, ours=ours)
            return
        self._hear_more(update.utterance, ours=ours, new=not same)
        if ours and self._began[0] == update.utterance:
            self._whole = self._began

    def _notice_silence(self, utterance: str) -> None:
        """An end may be missing that nobody has noticed yet."""
        for name, at in self._open.items():
            if name != utterance and self._last_words - at >= self.options.silence - 0.002:
                self._way_out.cut(name)

    def _notice_long_silence(self) -> None:
        """The same when nobody speaks: sentences that have been open for too long lost their end."""
        silent = self.options.silence - 0.002
        # An "um" may be among the others. It adds nothing to a hold. A whole sentence since makes up for it.
        others = {} if self._way_out.held else self._others
        others = {name: at for name, at in others.items() if at >= self._whole[1]}
        for name, at in [*self._open.items(), *others.items()]:
            said = self._transcript.get(name)
            if self._now() - at >= silent and not (said is not None and said.aside):
                self._way_out.cut(name)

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
