"""Which of the person's numbered requests a message belongs to. See "When a request is open" in the contract.

The device gives a number to everything that opens a request. Every task and action names the newest
number it belongs to, also while the person is still speaking. A number that turns out to be a noise or
side talk is answered on its own with ``ignored``, and earlier work goes on under its own number.
``ignored`` may only name a number that was heard to its end. The end of work names the newest number
that it was reported under. If that sentence was never finished, the device settles it once the person
has stopped speaking. An end spares earlier words that are still being spoken, as when the person types
meanwhile. They get an answer of their own once they are finished.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

#: Words can overtake the message that numbers them, because they travel on another track.
OVERTAKEN_S = 1.0
#: How long the first step waits for such a number. The device refuses a step without one.
NUMBER_S = 0.15
KEEP = 50


@dataclass(frozen=True)
class _Ask:
    """One number. ``utterance`` is ``None`` until words come, ``ours`` until it is clear who they are for."""

    opened: float
    utterance: str | None = None
    ours: bool | None = None
    over: bool = False  # heard to its end
    lost: bool = False  # its end is missing
    cut: bool = False  # it was cut off, but there was no work to hold. It gets no ``listening``
    late: bool = False  # the person typed or pressed Resume before any word. It may have been a noise
    taken: float | None = None  # when words took such a number. Their own may be on its way
    noise: float | None = None  # when ``utterance`` was last heard, if it has said nothing but "um" so far

    @property
    def silent(self) -> bool:
        return (self.utterance is None or self.noise is not None) and not self.over and not self.lost

    def expires(self, patience: float, silence: float) -> float:
        """When this speech counts as a noise, if no words come."""
        return (
            self.opened + patience
            if self.noise is None
            else max(self.opened + patience, self.noise + silence)
        )


@dataclass(frozen=True)
class _Unnumbered:
    """Words whose number has not come yet."""

    utterance: str
    since: float
    ours: bool | None = None
    finished: bool = False
    lost: bool = False


class Asks:
    """Matches numbers to utterances. Times are in seconds."""

    def __init__(self) -> None:
        self._used = False  # whether this device numbers its requests at all
        self._reset()

    def _reset(self) -> None:
        self._numbers: dict[int, _Ask] = {}
        self._ignored: frozenset[int] = frozenset()  # the device was told
        self._again: frozenset[int] = frozenset()  # of those, the ones it may not have heard
        self._sent = 0  # the newest number that a task or step named
        self._carried: frozenset[int] = frozenset()  # all of those. The end of the work settles them
        self._ended = 0  # this number and all before it are settled, because the work ended
        self._spared: frozenset[int] = frozenset()  # of those, the ones that were still being spoken
        self._told: frozenset[int] = frozenset()  # the device knows that these were heard
        self._noticed = 0  # the newest number that it got ``listening`` for
        self._unnumbered: _Unnumbered | None = None

    # ---- questions ---------------------------------------------------------------------------

    @property
    def current(self) -> int | None:
        """The newest open number that the work certainly belongs to."""
        ours = {n for n, ask in self._numbers.items() if ask.ours} | self._carried
        return max((n for n in ours - self._ignored if n > self._ended), default=None)

    @property
    def newest(self) -> int | None:
        """The newest number that the device still wants news of, whoever its words are for."""
        return max((n for n in self._numbers if not self.is_settled(n)), default=None)

    def is_any_open(self, since: float) -> bool:
        """Whether the device waits for news of a number that was opened after ``since``.

        It gives up by itself in the end, and does not say so.
        """
        return any(ask.opened > since and not self.is_settled(n) for n, ask in self._numbers.items())

    def began(self, utterance: str) -> float | None:
        """When the speech of this utterance began, if the device has numbered it."""
        return min((self._numbers[n].opened for n in self.numbers_of(utterance)), default=None)

    def wordless_since(self, after: float) -> float | None:
        """When the newest speech began that has said nothing yet, if that was after ``after``.

        Not speech that the person typed over: it may have been a noise.
        """
        silent = (ask for n, ask in self._numbers.items() if ask.silent and not self.is_settled(n))
        return max((ask.opened for ask in silent if not ask.late and ask.opened > after), default=None)

    @property
    def heard(self) -> int | None:
        """The newest number that was heard to its end, and that is or may be for us."""
        return max(self._heard, default=None)

    @property
    def _heard(self) -> frozenset[int]:
        """All of those that the device still wants news of."""
        over = {n for n, ask in self._numbers.items() if ask.over and ask.ours is not False}
        return frozenset(n for n in over - self._ignored if n > self._ended)

    @property
    def undecided(self) -> bool:
        """Whether it is still open if the words of ``heard`` were for us."""
        return self.heard is not None and self._numbers[self.heard].ours is None

    @property
    def closing(self) -> int | None:
        """The number with which the work ends."""
        return max((self._heard | self._carried) - self._ignored, default=None)

    @property
    def due(self) -> bool:
        """Whether something was heard to its end that the device has not been answered."""
        return bool(self.unanswered)

    @property
    def unanswered(self) -> tuple[int, ...]:
        """All of those."""
        return tuple(sorted(self._heard - self._told))

    @property
    def not_ours(self) -> tuple[int, ...]:
        """Numbers that were heard to their end, were not for us, and still have to be ignored.

        Not those that work was reported under: the device would take no more news of it. Nor those whose end
        is missing: it may have been for us.
        """
        over = (n for n, ask in self._numbers.items() if ask.over and ask.ours is False and not ask.lost)
        answered = (self._ignored - self._again) | self._carried
        open_ones = (n for n in over if n > self._ended or n in self._spared)
        return tuple(sorted(n for n in open_ones if n not in answered))

    @property
    def missed(self) -> tuple[int, ...]:
        """Numbers that were heard to their end and ignored, but whose answer the device may not have got.

        Also those with words for us, such as a "stop" before any work was shown.
        """
        return tuple(sorted(n for n in self._again if self.is_over(n)))

    @property
    def unnoticed(self) -> int | None:
        """The newest number with words that may be for us, if the device has heard nothing about it yet."""
        said = (n for n, a in self._numbers.items() if (a.utterance or a.ours) and a.ours is not False)
        newest = max((n for n in said if not self.is_settled(n)), default=0)
        return newest if newest > max(self._sent, self._noticed) else None

    def unexplained(self, since: float) -> int | None:
        """The oldest number that the device has heard nothing about.

        Not one whose end is missing, or that was heard to its end: those are answered in other ways.
        """
        after = max(self._sent, self._noticed, self._ended)
        open_ones = {n: a for n, a in self._numbers.items() if a.opened > since and not a.over}
        waiting = (n for n, a in open_ones.items() if not (a.lost or a.cut or a.ours is False))
        return min((n for n in waiting if n > after and n not in self._ignored), default=None)

    def is_alone(self, number: int | None) -> bool:
        """Whether the device has given no newer number, and waits for nothing on an earlier one."""
        earlier = (n for n, ask in self._numbers.items() if n < (number or 0) and ask.ours is not False)
        return max(self._numbers, default=0) <= (number or 0) and all(map(self.is_settled, earlier))

    def is_over(self, number: int | None) -> bool:
        """Whether this number was heard to its end."""
        return number in self._numbers and self._numbers[number].over

    def next_noise(self, patience: float, silence: float) -> float | None:
        """When the first number that still has no words expires. See :meth:`expire`."""
        silent = (ask for ask in self._numbers.values() if ask.silent)
        return min((ask.expires(patience, silence) for ask in silent), default=None)

    def wait_for_number(self, now: float) -> float:
        """How many seconds a step should still wait for the number of the newest words."""
        early = self._unnumbered
        wait = OVERTAKEN_S if self._used and self.current is None else NUMBER_S
        return max(0.0, early.since + wait - now) if early and early.ours is not False else 0.0

    def is_hopeless(self, utterances: Iterable[str]) -> bool:
        """Whether the device would refuse all that comes of these words, because no open number is theirs.

        That happens when speech goes on after Stop, for example. The person has to start again.
        """
        names = set(utterances)
        mine = (n for n, ask in self._numbers.items() if ask.ours or ask.utterance in names)
        return self._used and self.current is None and all(map(self.is_settled, mine))

    # ---- what the person does ----------------------------------------------------------------

    def _put(self, changed: dict[int, _Ask]) -> None:
        merged = {**self._numbers, **changed}
        self._numbers = {n: merged[n] for n in sorted(merged)[-KEEP:]}

    def _judge(self, utterance: str, ours: bool) -> None:
        """Notes who every number of an utterance is for. Words for someone else stay that."""
        self._put(
            {
                n: replace(ask, ours=ours)
                for n, ask in self._numbers.items()
                if ask.utterance == utterance and ask.ours is not False
            }
        )
        early = self._unnumbered
        if early is not None and early.utterance == utterance and early.ours is not False:
            self._unnumbered = replace(early, ours=ours)

    def _claim(self, utterance: str, now: float) -> bool:
        """Gives an utterance the oldest number that has no words yet.

        Speech that was cut off before its first word comes last: its words were lost. If there are only such
        numbers, it is what the person says next, so it makes up for all of them. Before those comes speech
        that was followed by typing or Resume: most likely it was a noise.
        """
        free = {n: a for n, a in self._numbers.items() if a.utterance is None and not a.over}
        silent = [n for n, a in free.items() if not (a.late and self.is_settled(n))]
        whole = [n for n in silent if not (self._numbers[n].lost or self._numbers[n].cut)]
        fresh = [n for n in whole if not self._numbers[n].late] or whole
        mine = [min(fresh)] if fresh else silent
        found = {n: replace(self._numbers[n], utterance=utterance, lost=False, cut=False) for n in mine}
        self._put({n: replace(a, taken=now if a.late else None) for n, a in found.items()})
        return bool(mine)

    def _give_back(self, now: float) -> _Ask | None:
        """Words that just took the number of what may have been a noise. Their own comes only now."""
        recent = (n for n, a in self._numbers.items() if a.taken is not None and now - a.taken <= OVERTAKEN_S)
        number = max(recent, default=None)
        if number is None:
            return None
        found = self._numbers[number]
        self._put({number: _Ask(found.opened, late=True)})
        return replace(found, opened=now, late=False, taken=None)

    def opened(self, number: int, now: float, *, again: bool = False) -> None:
        """New speech started. Its words come later, or have just begun to.

        ``again`` if the device may only repeat a number that got lost, and the words of it with it.
        """
        early, self._unnumbered = self._unnumbered, None
        self._used = True
        if number in self._numbers:
            return
        if early is None or now - early.since > OVERTAKEN_S:
            self._put({number: (None if again else self._give_back(now)) or _Ask(now, cut=again)})
        else:
            self._put({number: _Ask(now, early.utterance, early.ours, early.finished, early.lost)})

    def words(self, utterance: str, now: float) -> None:
        """Words of an utterance. The first ones belong to the oldest number that has none."""
        known = self.knows(utterance)
        self._put({n: replace(self._numbers[n], noise=None) for n in self.numbers_of(utterance)})
        waiting = self._unnumbered is not None and self._unnumbered.utterance == utterance
        if not known and not waiting and not self._claim(utterance, now):
            self._unnumbered = _Unnumbered(utterance, now)

    @property
    def _unused(self) -> tuple[int, ...]:
        """Numbers that no utterance has taken, in the order in which the next one would take them."""
        free = [n for n, a in self._numbers.items() if a.utterance is None and a.silent]
        return tuple(sorted(free, key=lambda n: (self._numbers[n].late, n)))

    def noise(self, utterance: str, now: float, *, final: bool) -> None:
        """An utterance has said nothing so far. It takes its number, or the next words would get that one.

        Not a number whose speech was cut off: a noise does not make up for that.
        """
        mine = self.numbers_of(utterance) or self._unused[:1]
        said = {n: replace(self._numbers[n], utterance=utterance, noise=now) for n in mine}
        self._put({n: replace(a, ours=False, over=True) if final else a for n, a in said.items()})

    def unclear(self, utterance: str) -> None:
        """An utterance ended, and nobody can tell what it asks for, while words before it miss their end.

        It takes its number like a noise. But that is answered with a question, as if its end were missing.
        """
        for number in self.numbers_of(utterance) or self._unused[:1]:
            self._put(
                {number: _Ask(self._numbers[number].opened, utterance, ours=True, over=True, lost=True)}
            )

    def goes_on(self, utterance: str, now: float) -> None:
        """An utterance was cut off and goes on. The device may have taken that for new speech."""
        if not self._claim(utterance, now):
            self._unnumbered = _Unnumbered(utterance, now)

    def leave_out(self, utterance: str) -> None:
        """An utterance was not meant for us."""
        self._judge(utterance, ours=False)

    def numbers_of(self, utterance: str) -> tuple[int, ...]:
        """The numbers that the words of this utterance have come under."""
        return tuple(n for n, ask in self._numbers.items() if ask.utterance == utterance)

    def utterance_of(self, number: int) -> str:
        """The words that came under this number, if any did."""
        return self._numbers[number].utterance or "" if number in self._numbers else ""

    def knows(self, utterance: str) -> bool:
        """Whether there is any."""
        return bool(self.numbers_of(utterance))

    def is_settled(self, number: int) -> bool:
        """Whether the device takes no more news of this number."""
        return number in self._ignored or number <= self._ended

    def is_closed(self, utterance: str) -> bool:
        """Whether every number of these words is settled. The device then refuses all that comes of them."""
        mine = self.numbers_of(utterance)
        return bool(mine) and all(map(self.is_settled, mine))

    def reconsider(self, utterance: str) -> None:
        """What looked like side talk may be for us after all. Not if the device was told otherwise."""
        mine = {n: ask for n, ask in self._numbers.items() if ask.utterance == utterance}
        self._put({n: replace(ask, ours=None) for n, ask in mine.items() if not self.is_settled(n)})
        if self._unnumbered is not None and self._unnumbered.utterance == utterance:
            self._unnumbered = replace(self._unnumbered, ours=None)

    def finish_spared(self, utterance: str) -> None:
        """Words end that were still being spoken at the end of the work. Nothing came of them after it."""
        mine = [n for n in self.numbers_of(utterance) if n in self._spared]
        self._put({n: replace(self._numbers[n], ours=False, over=True, lost=False) for n in mine})

    def inherit(self, old: str, new: str) -> None:
        """A sentence that was given up goes on after all, under another name."""
        mine = {n: a for n, a in self._numbers.items() if a.utterance == old}
        mine = {n: replace(a, utterance=new, noise=None) for n, a in mine.items()}
        self._put({n: a if self.is_settled(n) else replace(a, over=False) for n, a in mine.items()})
        self.reconsider(new)

    def accept(self, utterances: Iterable[str]) -> None:
        """The work is about these utterances too."""
        for utterance in utterances:
            self._judge(utterance, ours=True)

    def finished(self, utterance: str) -> None:
        """An utterance is complete."""
        over = {n: replace(ask, over=True) for n, ask in self._numbers.items() if ask.utterance == utterance}
        self._put(over)
        if self._unnumbered is not None and self._unnumbered.utterance == utterance:
            self._unnumbered = replace(self._unnumbered, finished=True)

    # ---- ends that are missing ---------------------------------------------------------------

    def lost_its_end(self, number: int | None) -> bool:
        """Whether the end of what was said under this number is missing."""
        return number in self._numbers and self._numbers[number].lost

    @property
    def has_open_end(self) -> bool:
        """Whether the end of any request is missing that the device still waits for."""
        return any(ask.lost and not self.is_settled(n) for n, ask in self._numbers.items())

    def may_be_newer(self, number: int | None) -> bool:
        """Whether there are later words, and nobody has decided yet if they are for us."""
        later = (a for n, a in self._numbers.items() if n > (number or 0) and a.utterance is not None)
        early = self._unnumbered
        return any(a.ours is None for a in later) or (early is not None and early.ours is None)

    def has_lost_end(self, utterance: str) -> bool:
        """The same for words, whatever their number is."""
        return any(ask.lost for ask in self._numbers.values() if ask.utterance == utterance)

    def cut_silent(self) -> None:
        """The connection was lost, with nothing to hold. Nobody can say if this speech still goes on."""
        self._put({n: replace(ask, cut=True) for n, ask in self._numbers.items() if ask.silent})

    def no_sign(self, utterance: str) -> None:
        """A piece of this speech is missing. Until the person was asked about it, nothing is said."""
        self._put({n: replace(self._numbers[n], cut=True) for n in self.numbers_of(utterance)})

    def lose_end(self, utterance: str) -> None:
        """These words were cut off."""
        mine = {n: a for n, a in self._numbers.items() if a.utterance == utterance and not a.over}
        self._put({n: replace(ask, lost=True) for n, ask in mine.items()})
        if self._unnumbered is not None and self._unnumbered.utterance == utterance:
            self._unnumbered = replace(self._unnumbered, lost=True)

    def found_end(self, utterance: str) -> None:
        """They go on, or they ended after all."""
        mine = self.numbers_of(utterance)
        if mine:  # an earlier number is of a part that was cut off for good
            self._put({max(mine): replace(self._numbers[max(mine)], lost=False)})
        if self._unnumbered is not None and self._unnumbered.utterance == utterance:
            self._unnumbered = replace(self._unnumbered, lost=False)

    def lose_silent(self) -> tuple[int, ...]:
        """Speech that had no words yet was cut off. It may have been about the work, so it belongs to it."""
        silent = {n: a for n, a in self._numbers.items() if a.silent and not (a.late or self.is_settled(n))}
        self._put({n: replace(ask, ours=True, lost=True) for n, ask in silent.items()})
        return tuple(silent)

    # ---- numbers without words ---------------------------------------------------------------

    def without_number(self) -> None:
        """Something was typed without a number, so this device does not use them."""
        self._used = False

    def complete(self, number: int) -> None:
        """All of this number was heard: it was typed, or needs no words.

        Earlier speech without words stays: the person may have just begun, and the words come later.
        """
        self._used = True
        self._put({n: replace(a, late=True) for n, a in self._numbers.items() if n < number and a.silent})
        self._put({number: _Ask(0.0, ours=True, over=True)})

    def expire(self, now: float, patience: float, silence: float) -> None:
        """Speech that never had words was a noise. Not while somebody still says "um": words may follow."""
        silent = {n: a for n, a in self._numbers.items() if a.silent}
        noises = {n: a for n, a in silent.items() if a.expires(patience, silence) <= now}
        self._put({n: replace(ask, ours=False, over=True) for n, ask in noises.items()})

    # ---- what the device was told ------------------------------------------------------------

    def sent(self, number: int | None) -> None:
        """A task or a step named this number."""
        self._sent = max(self._sent, number or 0)
        if number is not None:
            self._carried = frozenset(sorted({*self._carried, number})[-KEEP:])

    def noticed(self, number: int) -> None:
        """The device got ``listening`` for this number. That claims nothing, so it can still be ignored."""
        self._noticed = max(self._noticed, number)

    def notice_again(self) -> None:
        """The device needs a new sign of life."""
        self._noticed = 0

    def ended(self, number: int | None) -> None:
        """The device was told that the work is done or has failed."""
        if (number or 0) > self._ended:
            earlier = {n: ask for n, ask in self._numbers.items() if n < (number or 0)}
            self._spared = frozenset(
                n
                for n, ask in earlier.items()
                if ask.utterance is not None
                and not (ask.over or ask.lost)
                and (n in self._spared or not self.is_settled(n))
            )
            self._ended = number or 0
        self._carried = frozenset()

    def dropped(self) -> None:
        """The work is gone without an end. Its numbers still need an answer."""
        self._carried = frozenset()

    def told(self) -> None:
        """The device was answered about ``heard``."""
        newest = self.heard or 0
        self._told = frozenset(n for n in {*self._told, *self._numbers} if n <= newest)

    def ignored(self, number: int) -> None:
        """The device was told that this number was not for us."""
        self._ignored = frozenset(sorted({*self._ignored, number})[-KEEP:])
        self._again = self._again - {number}

    def ignored_again(self) -> None:
        """The device may have missed the last of these answers, with the connection."""
        self._again = frozenset(n for n in self._ignored if n > self._sent)

    def close(self) -> None:
        """The person pressed Stop. The device expects no answer to anything from before."""
        self._reset()
