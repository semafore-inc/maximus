"""Makes one sentence of speech that reaches us in pieces.

A microphone can go quiet in the middle of a sentence: a lost connection, a muted track. What follows soon
must never be taken for a sentence of its own, because "do not", a gap, "delete the files" is one request.
Unless the recogniser vouches for all of it, nobody knows what was said in between. Then nothing is done
with either piece, and the person is asked to say it again. What they say after that is a sentence of its
own, without a word of the one that was cut off.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from .hearing import count_words, gives_up, what_follows
from .messages import MAX_TYPED_CHARS, WordUpdate
from .noises import meaning
from .rules import limits, open_negation, plain

#: ``live``: more may come. ``final``: this part is complete. ``gap``: the audio stopped, and everything up to
#: there is known. ``lost``: some of what was said is not known. ``over``: no more words. The recogniser knows
#: all of the speech this part belongs to, also across gaps. It says nothing about an earlier ``lost`` part.
PartState = Literal["live", "final", "gap", "lost", "over"]
#: Words that come sooner than this after we asked may be the rest of the sentence. Then we ask once more.
REACT_S = 3.0
#: Unless they begin with all that we know of that sentence, and that is at least this many words. Then
#: somebody says it again, and that is no rest of it.
REPEATED_WORDS = 3


@dataclass(frozen=True)
class Part:
    """One part of what is being said, as heard so far. Numbers rise within a ``source``."""

    source: str
    number: int
    text: str
    state: PartState
    #: Each word of ``text.split()`` and when it began, in seconds on the clock of the event loop, if known.
    words: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True)
class _Merged:
    """A part whose sentence ended before the part itself did."""

    part: tuple[str, int]
    limits: int  # a hash of its words that may stop or limit the work
    words: int  # how many it had


@dataclass(frozen=True)
class _Speech:
    name: str
    source: str
    number: int
    before: str = ""  # what earlier parts said
    text: str = ""
    cut: bool = False  # the newest part ended, but the speech did not
    unsure: bool = False  # it is not known whether more was said. After a ``gap`` alone, nothing was
    lost: bool = False
    lost_in: int | None = None  # the newest part with a missing piece
    asked: float | None = None  # when the person was asked to say it again
    ended: bool = False  # so did the request it belonged to. Only this part itself can still go on
    carried: bool = False  # it began in a request that is over, and nothing was said since
    earlier: tuple[_Merged, ...] = ()  # the parts before this one
    began_asked: bool = False  # the newest part began after the person was asked


@dataclass(frozen=True)
class Joined:
    """The whole speech so far. ``goes_on`` is true for the first words after a cut."""

    update: WordUpdate
    goes_on: bool = False
    again: str | None = None  # it was given up under this name, and goes on after all


@dataclass(frozen=True)
class _GivenUp:
    name: str
    part: tuple[str, int]
    said: int  # a hash of what that part said. Its words are not kept
    words: int  # how many it had, without the sounds at its end
    limits: int  # a hash of those that may stop or limit the work
    exactly: int  # a hash of all of it, with its punctuation
    lost: bool  # a piece of it was known to be missing


class OneSpeech:
    """Joins parts until the speech is known to be over."""

    def __init__(self) -> None:
        self._count = 0
        self._open: _Speech | None = None
        self._closed: tuple[tuple[str, int], ...] = ()  # the last parts that are over
        self._given_up: tuple[_GivenUp, ...] = ()  # the last ones
        self._merged: tuple[_Merged, ...] = ()  # the last ones
        self._skip: dict[tuple[str, int], int] = {}  # words of a part that belong to an earlier sentence
        self._no = ""  # a "do not" that was cut off long ago. It belongs to whatever is said next
        self._given: tuple[str, str] = ("", "")  # the speech that got it, and those words
        self._last_time = False  # it was given once before

    @property
    def cut(self) -> bool:
        """Whether speech was cut off and has neither gone on nor ended."""
        return self._open is not None and self._open.cut

    @property
    def waits(self) -> bool:
        """Whether a sentence was cut off and nobody knows its end, also while new words are being said."""
        speech = self._open
        return speech is not None and not speech.ended and (speech.cut or speech.lost or speech.unsure)

    @property
    def lost(self) -> bool:
        """Whether some of it is not known."""
        return self._open is not None and self._open.lost

    @property
    def text(self) -> str:
        """The speech that is still open."""
        return self._open.text if self._open is not None else ""

    @property
    def name(self) -> str | None:
        """The utterance that is still open."""
        return self._open.name if self._open is not None and not self._open.ended else None

    def asked(self, now: float) -> None:
        """The person was asked to say it again. Only words from after that can make up for a lost piece.

        The first time counts, so that somebody who answers quickly is asked twice at most.
        """
        if self._open is not None:
            first = self._open.asked if self._open.asked is not None else now
            self._open = replace(self._open, cut=True, unsure=True, asked=first)

    def was_asked(self) -> bool:
        """Whether the person was asked to say it again."""
        return self._open is not None and self._open.asked is not None

    @property
    def keeps_no(self) -> bool:
        """Whether a "do not" of a sentence that was given up belongs to the next words."""
        return bool(self._no)

    def answered(self, now: float) -> bool:
        """Whether words from now on can be the answer to that."""
        asked = self._open.asked if self._open is not None else None
        return asked is not None and now >= asked + REACT_S

    def says_again(self, part: Part | None, text: str) -> bool:
        """Whether the person was asked, and now says the cut sentence once more, from its first word."""
        speech = self._open
        if speech is None or not speech.unsure or speech.asked is None or self._no:
            return False
        if part is None or not self._is_open(part):
            return self.waits and _repeats(speech.text, text)
        return speech.began_asked and _repeats(speech.before, text)

    def leave_out(self, part: Part | None) -> None:
        """Takes this part, which is the newest, out of the speech that was cut off before it."""
        speech = self._open
        if speech is None or part is None or not self._is_open(part) or not speech.earlier:
            return
        (source, number), earlier = speech.earlier[-1].part, speech.earlier[:-1]
        self._open = replace(
            speech, source=source, number=number, before="", text=speech.before, cut=True, earlier=earlier
        )

    def holds(self, name: str | None) -> bool:
        """Whether this utterance is the speech that is still open."""
        return name is not None and self.name == name

    def adopt(self, name: str, part: Part) -> None:
        """Speech that needed no joining so far was cut off. What is said next belongs to it."""
        self._open = _Speech(name, part.source, part.number, text=part.text, cut=True, unsure=True)

    def goes_on_in(self, part: Part) -> bool:
        """Whether this is the part that was heard last, and not something new."""
        return self._is_open(part)

    def own_words(self, part: Part) -> str | None:
        """What is known of this part, if its end is missing. Nothing, if it made up for an earlier end.

        ``None`` if it is not the newest part, or needs nothing.
        """
        if self._open is None or not self._is_open(part):
            return None
        if self._open.cut:
            return self._open.text.removeprefix(self._open.before).strip()
        return "" if self._open.earlier else None

    def is_late(self, part: Part) -> bool:
        """Whether the sentence of this part was over before the part itself was."""
        return any(merged.part == (part.source, part.number) for merged in self._merged)

    def take(self, part: Part, now: float, *, active: bool = False) -> Joined | None:
        """The whole speech with this part, or ``None`` if the part changes nothing.

        ``active`` says whether there is work that it could still stop or limit.
        """
        given_up = self._goes_on_after_all(part)
        self._reopen(part, active)
        if skip := self._skip.get((part.source, part.number)):
            part = replace(part, text=what_follows(part.text.split(), skip))
        if given_up is None and (part.source, part.number) in self._closed:
            return None
        if part.state == "over":
            return self._over(part)
        silent = not plain(part.text)
        if silent and part.state != "lost" and not self._is_open(part):
            return None  # a noise. It must neither finish what was cut off nor use up a "do not"
        if self._is_open(part) and self._open is not None and part.state == "final" and silent:
            # It ends with nothing, but there were words. They may have said "wait", so the end is missing.
            self._open = replace(self._open, cut=True, unsure=True)
            return Joined(WordUpdate(self._open.name, self._open.text, False))
        if self._is_open(part) and self._open is not None and silent:
            if part.state == "live":
                return None  # it says nothing about the words that we know
            part = replace(part, text=self._open.text.removeprefix(self._open.before).strip())
        speech, goes_on = self._place(part, now)
        text = _join(speech.before, part.text)
        too_long = len(text) > MAX_TYPED_CHARS
        if too_long:  # it grows with every cut, and all of it is read again each time
            text = text[-MAX_TYPED_CHARS:]
        if part.state == "lost" and part.number != speech.lost_in:
            # Another piece is missing. An earlier question was not about that.
            speech = replace(speech, asked=None, lost_in=part.number)
        stops = part.state == "final" and gives_up(part.text)  # that needs nothing from before it
        lost = part.state == "lost" or too_long or (speech.lost and not stops)
        final = part.state == "final" and not lost
        self._open = replace(speech, text=text, lost=lost, cut=part.state != "live")
        if final:
            self.close(over=True)
        return Joined(WordUpdate(speech.name, text, final), goes_on, given_up)

    def _reopen(self, part: Part, active: bool) -> None:
        """The late end of a part whose sentence was finished without it asks for nothing new.

        Unless it may stop or limit work that still goes on.
        """
        key = (part.source, part.number)
        found = next((m for m in self._merged if m.part == key), None)
        now = limits(part.text)
        if active and found is not None and now and hash(now) != found.limits:
            self._merged = tuple(m for m in self._merged if m is not found)
            self._closed = tuple(k for k in self._closed if k != key)
            self._skip = {**dict(list(self._skip.items())[-20:]), key: found.words}

    def _goes_on_after_all(self, part: Part) -> str | None:
        """The name of a sentence that was given up, if this part has something new for it."""
        key, text = (part.source, part.number), _join("", part.text)
        found = next((g for g in self._given_up if g.part == key), None)
        if found is None or part.state == "over" or not text:
            return None
        said, now = meaning(text), limits(text)
        warns = bool(now) and hash(now) != found.limits
        if part.state != "lost" and (
            hash(said) == found.said or (len(said.split()) <= found.words and not warns)
        ):
            return None  # words that were taken back or spelled differently are nothing new
        if part.state == "lost" and found.lost and hash(text) == found.exactly:
            return None
        self._given_up = tuple(g for g in self._given_up if g is not found)
        self._closed = tuple(k for k in self._closed if k != key)
        self._no = ""  # this part has those words itself
        return found.name

    def _is_open(self, part: Part) -> bool:
        return self._open is not None and (self._open.source, self._open.number) == (part.source, part.number)

    def _place(self, part: Part, now: float) -> tuple[_Speech, bool]:
        """The speech this part belongs to, and whether it goes on after a cut."""
        if self._open is not None and self._open.ended and not self._is_open(part):
            self.close()
        speech = self._open
        if speech is None:
            self._count += 1
            name, before, self._no = f"speech-{self._count}", self._no, ""
            self._given = ("", "") if self._last_time else (name, before)
            self._last_time = False
            return _Speech(name, part.source, part.number, before=before), False
        if self._is_open(part):
            return speech, False
        lost, asked = speech.lost or (speech.unsure and not speech.carried), speech.asked
        if speech.carried and self.answered(now):
            lost, asked = False, None
        earlier = (*speech.earlier, _left_behind(speech))
        speech = replace(speech, source=part.source, number=part.number, before=speech.text, carried=False)
        speech = replace(speech, earlier=earlier, began_asked=asked is not None)
        return replace(speech, lost=lost, asked=asked), True

    def _over(self, part: Part) -> Joined | None:
        speech = self._open
        # A late word about earlier speech says nothing about what is being said now.
        if speech is None or not speech.cut or speech.source != part.source or part.number < speech.number:
            return None
        if speech.lost:
            return None
        if speech.carried:
            self.close()  # it ended with the request it belonged to
            return None
        self._open = replace(speech, number=part.number)
        self.close(over=True)
        return Joined(WordUpdate(speech.name, speech.text, True))

    def interrupt(self) -> None:
        """The connection was lost, or nothing came for a long time. The next words still belong to this."""
        if self._open is not None and self._open.ended:
            self.close()
        elif self._open is not None:
            self._open = replace(self._open, cut=True, unsure=True)

    def outlive(self, *, missing: bool = False) -> None:
        """The request ends here. Of cut speech, only what could turn the next words around goes on.

        That is a "do not" at its end, and the fact that a piece is missing. No other word is kept.
        ``missing`` is true if nobody was asked about its end so far, so that counts as a missing piece too.
        """
        speech = self._open
        if speech is not None and not speech.cut:
            self._open = replace(speech, ended=True)
            return
        left = open_negation(speech.text) if speech is not None else ""
        lost = speech is not None and (speech.lost or missing)
        if speech is None or not speech.cut or not (lost or left):
            self.close()
            return
        self._count += 1
        name = f"speech-{self._count}"
        self._open = replace(speech, name=name, before="", text=left, carried=True, lost=lost)

    def give_up(self) -> None:
        """Nobody finished the speech. Only a "do not" at its end is kept, for the next words."""
        left = open_negation(self.text)
        if self._open is not None:
            own = self._open.text.removeprefix(self._open.before).strip()
            key = (self._open.source, self._open.number)
            said, lost = meaning(own), self._open.lost
            left_out = _GivenUp(
                self._open.name, key, hash(said), len(said.split()), hash(limits(own)), hash(own), lost
            )
            self._given_up = (*self._given_up, left_out)[-20:]
        self.close(over=True)
        self._no = left

    def not_for_us(self, name: str) -> None:
        """This was talk with somebody else. A "do not" that it was given belongs to the words after it.

        Only once: the model may put a request aside because of those very words.
        """
        given, left = self._given
        if left and name == given:
            self._no, self._given = self._no or left, ("", "")
            self._last_time = True

    def close(self, *, over: bool = False) -> None:
        """Nothing more belongs to this speech. ``over`` if its last part has ended too."""
        if self._open is not None:
            parts = (*self._open.earlier, _left_behind(self._open))
            self._merged = (*self._merged, *(parts[:-1] if over else parts))[-20:]
            self._closed = (*self._closed, *(merged.part for merged in parts))[-40:]
        self._open = None

    def forget(self) -> None:
        """Forgets the words, but not how many there were: more may come of the same sentence."""
        if self._open is None:
            return
        before, text = _blank(self._open.before), _blank(self._open.text)
        self._open = replace(self._open, before=before, text=text)


def _left_behind(speech: _Speech) -> _Merged:
    own = speech.text.removeprefix(speech.before)
    return _Merged((speech.source, speech.number), hash(limits(own)), count_words(own.split()))


def _blank(text: str) -> str:
    """As many words that mean nothing, and a "do not" at the end."""
    left = open_negation(text).split()
    return " ".join([*["x"] * (count_words(text.split()) - len(left)), *left])


def _repeats(known: str, text: str) -> bool:
    """Whether ``text`` begins with every word that is known. The last one may have been cut off itself."""
    was, words = plain(known).split(), plain(text).split()
    if len(was) < REPEATED_WORDS or len(words) < len(was) or open_negation(known):
        return False
    return words[: len(was) - 1] == was[:-1] and words[len(was) - 1].startswith(was[-1])


def _join(before: str, after: str) -> str:
    return " ".join(f"{before} {after}".split())


def alone_if_it_stops(whole: WordUpdate, new: str) -> WordUpdate:
    """ "Never mind" after a cut is about all of it, whatever the words before the cut were."""
    return replace(whole, text=new) if whole.final and gives_up(new) else whole
