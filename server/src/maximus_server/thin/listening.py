"""What the person says and types: which request it belongs to, and what it stops.

Words may still change until their sentence is over. So they only wake the work, and the work decides when to
ask the model. Words that may stop or change something hold it at once.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

from .. import messages as m
from ..hearing import Judgement, Relation, Transcript
from ..joining import Joined, OneSpeech, Part
from ..leftovers import Leftovers
from ..models import ActionModel
from ..noises import says_nothing_yet
from ..refusals import is_no, is_yes
from ..rules import limits, open_negation, plain
from ..seeing import what_was_meant
from ..unsettled import goes_on, is_choice
from .desk import Desk
from .request import Pointed, Request, Sentence
from .sifting import Sieve
from .switching import Switch, merged
from .telling import Teller

UNHEARD = "I did not hear all of that. Please say it again."
TOO_MUCH = "That is too much for one request, so I have stopped. Please ask for one thing at a time."
MAX_REQUEST_CHARS = 16_000
KEEP_POINTED = 4
_NO = frozenset({"no", "nope", "nah", "not", "please", "thanks", "thank", "you", "don't", "do"})


class Ears:
    """Takes in words, and puts them into the request."""

    def __init__(
        self, desk: Desk, teller: Teller, *, stopped: Callable[[int], None], ended: Callable[[str], None],
        rests: Callable[[], None] = lambda: None, judge: ActionModel | None = None,
        thinker: ActionModel | None = None,
    ) -> None:  # fmt: skip
        self._desk, self._teller = desk, teller
        self._adopt, self._ended = stopped, ended  # a higher epoch was seen, and a request is over
        self._transcript, self._speech, self._left = Transcript(), OneSpeech(), Leftovers()
        self._switch = Switch(desk, teller, rests=rests, ended=ended)
        self.sieve = Sieve(
            desk,
            judge,
            thinker=thinker,
            takes=self._is_ours,
            drops=self._is_for_others,
            means=self._switch.means,
        )
        self._stopped = False  # after Stop, only words with a new number count
        self._open: dict[str, float] = {}  # sentences that go on, and when they were last heard
        self._nos: dict[str, str] = {}  # a "do not" whose sentence was cut off belongs to these words
        self._no = ""
        self._silence: asyncio.TimerHandle | None = None
        teller.closes = self.close  # later words of a sentence do not bring its request back

    # ---- from the device -------------------------------------------------------------------------

    def heard(self, update: m.WordUpdate) -> None:
        """Speech that the device recognised."""
        if update.epoch is not None:
            self._adopt(update.epoch)
        old = update.epoch is not None and update.epoch < self._desk.epoch
        if self._left.is_one(update.utterance, self._desk.now(), old=old) or self._stopped:
            return
        name, text = update.utterance, update.text
        blank_end = update.final and not plain(text) and name in self._open
        if self._no and name not in self._open and plain(text):
            self._nos, self._no = {name: self._no}, ""
        if name in self._nos:
            update = replace(update, text=f"{self._nos[name]} {text}", words=())
        if update.cut or blank_end:
            if plain(text):
                self._take(replace(update, final=False, cut=False))
            self._lose(name)
            return
        self._take(update)

    def sound_began(self, source: str, number: int, ago: float) -> None:
        """Somebody begins to speak. The first word comes later."""
        self._left.begins(f"{source}-{number}", self._desk.now() - ago)

    def spoken(self, part: Part) -> None:
        """Speech from the microphone. Parts of one sentence are only ever judged together."""
        desk, name = self._desk, f"{part.source}-{part.number}"
        if self._left.is_one(name, desk.now()) or self._stopped:
            return
        joined = self._speech.take(part, desk.now(), active=desk.request is not None)
        if joined is None:
            if part.state == "final" and not plain(part.text):
                self._teller.asks.noise(name, desk.now(), final=True)
                self._teller.tend()
            return
        self._goes_on(joined, name)
        words = tuple(m.Word(word, desk.clock.at(moment)) for word, moment in part.words)
        whole = len(words) == len(joined.update.text.split())
        self._take(replace(joined.update, words=words if whole else ()))
        if self._speech.lost:
            self._watch(desk.options.unheard)

    def _goes_on(self, joined: Joined, own: str) -> None:
        """Speech that was cut off goes on. The device may have taken that for new speech."""
        asks, name = self._teller.asks, joined.update.utterance
        if joined.again is not None:
            asks.inherit(joined.again, name)
        elif own != name and asks.knows(own):
            asks.inherit(own, name)
        elif joined.goes_on:
            asks.goes_on(name, self._desk.now())

    def typed(self, typed: m.Typed) -> None:
        """A finished sentence that is certainly for us."""
        desk, asks = self._desk, self._teller.asks
        self._adopt(typed.epoch)
        if typed.epoch < desk.epoch:
            return
        self._stopped = False
        desk.counters["typed"] += 1
        if typed.ask is None:
            asks.without_number()
        else:
            asks.complete(typed.ask)
        self._take(m.WordUpdate(f"typed-{desk.counters['typed']}", typed.text, True), typed=True)

    def asked(self, number: int, source: str | None) -> None:
        """The device opened a request, by speech whose words are still to come, or by Resume."""
        self._stopped = False
        self._left.numbered(self._desk.now())
        if source == "resume":
            self._teller.asks.complete(number)
        else:
            self._teller.asks.opened(number, self._desk.now())

    def stop(self) -> None:
        """What is still being said belongs to what was stopped."""
        self._stopped = True
        self._left.stop(self._desk.now())
        self.sieve.forget()
        self.close()

    def close(self) -> None:
        """The request is over. Later words are for the next one."""
        self._transcript.close()
        self._speech.outlive()
        self._open, self._nos = {}, {}
        self._watch(None)
        self.sieve.close()

    def forget(self) -> None:
        """Forgets every word."""
        self.sieve.forget()
        self._desk.overheard = ()
        self.close()
        self._speech.forget()
        self._no = ""

    def cut(self) -> tuple[str, ...]:
        """The connection is lost, and with it the end of what is being said."""
        self._speech.interrupt()
        self._teller.asks.cut_silent()
        cut, self._open = tuple(self._open), {}
        self._watch(None)
        return cut

    # ---- words -----------------------------------------------------------------------------------

    def _take(self, update: m.WordUpdate, *, typed: bool = False) -> None:
        desk, asks = self._desk, self._teller.asks
        name, active = update.utterance, desk.request is not None
        if not typed and self._is_noise(update):
            asks.noise(name, desk.now(), final=update.final)
            self._teller.tend()
            return
        if not typed:
            asks.words(name, desk.now())
        later = self._transcript.after_stop(update, active=active)
        before = self._transcript.get(name)
        judged = Judgement(Relation.ASIDE, False)
        if later is not None:
            by_words = not self.sieve.judges  # who can tell what they mean does not go by lists
            judged = self._transcript.update(later, active=active, typed=typed or not by_words)
        if update.final:
            asks.finish_spared(name)
            asks.finished(name)
        if later is not None:
            self._judge(judged, later, before.text if before is not None else "", typed)
        elif update.final:
            asks.leave_out(name)
        self._teller.tend()
        self._teller.listening()

    def _is_noise(self, update: m.WordUpdate) -> bool:
        """Whether this says nothing. After a question of ours, "okay" does."""
        request, text = self._desk.request, update.text
        if update.utterance in self._open or not says_nothing_yet(text, final=update.final):
            return False
        answers = request is not None and request.state == "asking"
        return not (answers and (is_yes(text, asked=True) or is_no(text)))

    def _judge(self, judged: Judgement, update: m.WordUpdate, before: str, typed: bool) -> None:
        desk, relation, name = self._desk, judged.relation, update.utterance
        if relation is Relation.ASIDE:
            self.sieve.drop(name)
            self._teller.asks.leave_out(name)
            if update.final:
                self._leave_out(name)
            return
        stops = relation is Relation.ABANDONED
        judged_later = self.sieve.judges and self.sieve.has_choice(name)
        if stops and (desk.request is None or not judged_later or _is_stop(update.text)):
            self._abandon(name)
            return
        if update.final:
            self._open.pop(name, None)
        else:
            self._open = {**self._open, name: self._desk.now()}
        self._watch(self._desk.options.silence if self._open else None)
        if self._desk.request is None and relation in (Relation.HOLD, Relation.SAME):
            return
        corrects = stops or relation in (Relation.CHANGED, Relation.HOLD)
        news = corrects or bool(limits(update.text)[len(limits(before)) :])
        limiting = corrects or bool(limits(update.text))
        asked = self._desk.request.question if self._desk.request is not None else None
        answers = self._answers(update.text)
        if answers and update.final and self._switch.is_torn() and self._says_which(update):
            return
        if typed and (is_choice(update.text) or not self.sieve.judges):
            self.sieve.give_finished()
        elif self.sieve.holds(update, answers=answers, limits=limiting, stops=stops, typed=typed):
            if news and self._desk.request is not None and self._desk.request.running:
                self._halt()  # what is on its way is taken back, whoever said that
            return
        self._add(update, typed, asked=asked)
        if news:
            self._halt()

    def _answers(self, text: str) -> bool:
        """Whether this says yes or no to a question of ours."""
        request = self._desk.request
        asks = request is not None and request.state == "asking"
        return asks and (is_yes(text, asked=True) or is_no(text))

    def _says_which(self, update: m.WordUpdate) -> bool:
        """Whether this is only a yes or no to the question which task is meant."""
        yes = is_yes(update.text, asked=True)
        if not yes and not says_only_no(update.text):
            return False
        self._teller.asks.accept((update.utterance,))
        self.sieve.drop(update.utterance)
        self._switch.answers(yes=yes)
        return True

    def _is_ours(self, update: m.WordUpdate, asked: str) -> None:
        """Words that were kept apart are for us. ``asked`` is the question that was open when they began."""
        self._add(update, typed=False, asked=asked)
        if limits(update.text):
            self._halt()
        self._teller.tend()
        self._teller.listening()

    def _is_for_others(self, name: str) -> None:
        """Words turned out to be for somebody else."""
        self._teller.asks.leave_out(name)
        self._drop(name)
        self._teller.tend()

    def _leave_out(self, name: str) -> None:
        """A sentence turned out to be for somebody else, after it had begun as one for us."""
        if name in self._open:
            self._drop(name)

    def _drop(self, name: str) -> None:
        desk = self._desk
        self._open.pop(name, None)
        self._watch(desk.options.silence if self._open else None)
        if desk.request is None or all(one.name != name for one in desk.request.sentences):
            return
        desk.request = desk.request.without(name)
        if desk.request.sentences:
            self._halt()
        else:
            self._ended("not for us")

    def _abandon(self, name: str) -> None:
        """The person does not want it any more."""
        self.sieve.forget()
        if self._desk.request is None:
            self._teller.asks.leave_out(name)
            self._open.pop(name, None)
            return
        self._teller.asks.accept((name,))
        self._ended("abandoned")

    def _add(self, update: m.WordUpdate, typed: bool, *, asked: str | None = None) -> None:
        """Puts the words into the request. The first ones open one."""
        desk = self._desk
        request = desk.request or Request(desk.ids.task(), notes=desk.by_hand)
        desk.by_hand = ()
        version = request.version
        request = request.hears(Sentence(update.utterance, update.text, update.final, typed), asked=asked)
        if update.final:
            desk.talked("The person", update.text)
            request = self._continued(request, update.text)
        desk.request = replace(request, pointed=self._pointed(request, update))
        if sum(map(len, request.texts)) > MAX_REQUEST_CHARS:
            self._teller.asks.accept((update.utterance,))
            self._teller.say(TOO_MUCH)
            self._ended("failed")
            return
        if request.version != version or not request.read:
            desk.last_words = desk.now()
            if request.state == "asking":
                desk.request = replace(desk.request, state="working")
                self._teller.tell()
        desk.start()

    def _continued(self, request: Request, text: str) -> Request:
        """The request goes on with the last one that did not get to its end, if the words ask for that."""
        desk = self._desk
        goal = desk.goals[-1] if desk.goals else None
        if goal is None or len(request.sentences) != 1 or request.steps or not goes_on(text, [goal.text]):
            return request
        if self.sieve.judges and not is_choice(text):
            return request  # it is judged which task is meant
        desk.takes_up(goal, request.id)
        return merged(request, goal)

    def _pointed(self, request: Request, update: m.WordUpdate) -> tuple[Pointed, ...]:
        """The places that were pointed at. They are kept with their pictures, which are forgotten soon."""
        frames = self._desk.frames
        found = [
            Pointed(one.word, one.x, one.y, frame)
            for one in what_was_meant(update.words, frames, self._desk.trail)
            if (frame := frames.get(one.frame)) is not None
        ]
        known = [one for one in request.pointed if one not in found]
        return (*known, *found)[-KEEP_POINTED:]

    def _halt(self) -> None:
        """These words may stop or change something, so what has not begun is taken back."""
        request = self._desk.request
        if request is None:
            return
        self._desk.request = replace(request, rev=request.rev + 1)
        if request.announced:
            self._teller.tell()
        self._desk.restart("changed")

    # ---- ends that are missing -------------------------------------------------------------------

    def _watch(self, delay: float | None) -> None:
        """Speech whose end got lost must not stay open for ever."""
        if self._silence is not None:
            self._silence.cancel()
        self._silence = None
        if delay is not None:
            self._silence = asyncio.get_running_loop().call_later(delay, self._fell_silent)

    def _fell_silent(self) -> None:
        for name in tuple(self._open):
            self._lose(name)
        if self._speech.lost:  # and nothing of it was ever heard, so there is nothing to ask about
            self._speech.give_up()

    def lose(self, names: tuple[str, ...]) -> None:
        """The ends of these sentences are missing."""
        for name in names:
            self._lose(name)

    def _lose(self, name: str) -> None:
        """The rest may say the opposite. So the words do not count, and the person is asked to repeat it."""
        desk, asks = self._desk, self._teller.asks
        text = self._transcript.text(name)
        if self.sieve.is_others(name) and not limits(text):
            self._transcript.stop(name)
            self.sieve.drop(name)
            self._is_for_others(name)
            return
        self.sieve.drop(name)
        self._open.pop(name, None)
        self._watch(desk.options.silence if self._open else None)
        asks.lose_end(name)
        if self._speech.holds(name):
            self._speech.give_up()
        else:
            self._no = open_negation(text) or self._no
        self._transcript.stop(name)
        desk.counters["speech_cut"] += 1
        asks.accept((name,))
        request = desk.request or Request(desk.ids.task())
        note = "The end of a sentence was not heard, so it is left out. The person was asked to say it again."
        desk.request = replace(request.without(name).noted(note), state="asking", rev=request.rev + 1)
        self._teller.tell()
        self._teller.say(UNHEARD)
        desk.restart("cut")


def _is_stop(text: str) -> bool:
    """Whether a bare "stop" is among words that end the work. That is the brake, and it waits for nobody."""
    return "stop" in plain(text).split()


def says_only_no(text: str) -> bool:
    """Whether this is a no without anything else that they want."""
    return set(plain(text).split()) <= _NO
