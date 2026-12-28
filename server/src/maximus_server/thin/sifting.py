"""Keeps words apart until it is known whether they were said to Maximus, and what they mean for the work.

The microphone is always on. So while a request goes on, other words wait outside of it: they do not throw
away what the model is writing, but nothing that matters goes out before they are judged.

Words that may stop or limit something count at once if they are short, like "no, wait", or if they name
something of the request. Others only seem to, because talk is full of "but", "just" and "later". They stop
all that matters as well until they are judged. And if they were for others, the model still hears of them.

The first words of a request begin the work at once, and their judgement comes beside it. Until then nobody
sees or hears anything of that work. In a room where others were just talking, they wait outside as well.

Whatever counts at once is judged too, for what it means: a part of the task, a change, another task, or the
end of it. Until then the work stands still. So lists of words only ever make it pause.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace

from .. import messages as m
from ..hearing import is_side_talk
from ..models import ActionModel
from ..prompt import quoted
from ..refusals import is_yes
from ..rules import may_limit, plain, without_limits
from ..tasks import describe
from .addressed import KEEP_ASIDE, Meant, Scene, is_called
from .desk import Desk
from .judging import Addressee, about
from .meaning import Does, Understood
from .request import Request
from .switching import Change

#: So many words that may stop something need no judgement: nobody can take long to say "stop".
FEW_WORDS = 5
#: Shorter words prove nothing when they are in the request too.
LONG_WORD = 4
#: A sentence without an end, as from a video, holds up what matters for so long if it is talk of others.
TALKS_ON_S = 8.0
#: Half a sentence is judged with so many words, and again after so many more.
SOME_WORDS, MORE_WORDS = 3, 5
#: For so long after somebody else spoke, the room counts as one in which people talk.
ROOM_TALKS_S = 60.0


@dataclass(frozen=True)
class _Half:
    """What is known of a sentence that is not finished or not judged."""

    began: float
    asked: str  #: The question to the person that was open then.
    words: int = 0  #: So many it had when it was judged last.
    final: bool = False
    others: bool = False
    sure: bool = False  #: It is for us. Only what it means is open.
    stops: bool = False  #: It says nothing but "never mind" or the like.
    thought: bool = False  #: It was thought about, because it can be meant in two ways.
    agreed: bool = False  #: Half of it was enough to know that it goes on with the task.
    found: Understood | None = None  #: What came of it. It only waits for a sentence before it.
    tasks: tuple[str, ...] = ()  #: The tasks that the judge could name by a number.


class Sieve:
    """Says of each sentence whether it is kept out, and later gives it back or drops it."""

    def __init__(
        self, desk: Desk, model: ActionModel | None, *, thinker: ActionModel | None = None,
        takes: Callable[[m.WordUpdate, str], None], drops: Callable[[str], None],
        means: Callable[[str, Change], None],
    ) -> None:  # fmt: skip
        self._desk, self._takes, self._drops, self._means = desk, takes, drops, means
        self._judge = Addressee(model) if model is not None else None
        self._thinker = thinker
        self._ours: frozenset[str] = frozenset()
        self._held: dict[str, m.WordUpdate] = {}
        self._halves: dict[str, _Half] = {}
        self._others_spoke: float | None = None

    @property
    def judges(self) -> bool:
        """Whether anybody can say what words mean."""
        return self._judge is not None

    @property
    def busy(self) -> bool:
        """Whether a judgement is on its way."""
        return self._judge is not None and bool(self._judge.open)

    def holds(
        self, update: m.WordUpdate, *, answers: bool = False, limits: bool = False, stops: bool = False,
        typed: bool = False,
    ) -> bool:  # fmt: skip
        """Whether these words stay out of the request for now.

        ``answers``: they say yes or no to a question of ours. ``limits``: they may stop or change something.
        ``stops``: they say nothing but "never mind" or the like.
        """
        name, request = update.utterance, self._desk.request
        if self._judge is None:
            return False
        if name in self._ours:
            self._asks_sense(self._judge, update, stops=stops)
            return False
        inside = request is not None and any(one.name == name for one in request.sentences)
        half = self._halves.get(name) or _Half(self._desk.now(), request.question if request else "")
        self._halves = {**self._halves, name: replace(half, final=update.final)}
        if answers and name not in self._held:
            self._proves(name)  # talk before it is still judged, and is no part of the answer
            if not is_yes(update.text, asked=True):
                self._asks_sense(self._judge, update, stops=stops)
            return False
        at_once = limits and request is not None and not inside and _counts_at_once(update, request.text)
        if at_once or stops or typed or is_called(update.text):
            self._proves(name)
            self.give_finished()
            self._asks_sense(self._judge, update, stops=stops)
            return False
        if inside or (request is None and not self._held and not self._room_talks()):
            self._desk.unproven |= {name}
            self._ask(self._judge, update)
            return False
        self._keeps_out(update, half, limits=limits)
        if not half.agreed:
            self._ask(self._judge, update)
        return True

    def _keeps_out(self, update: m.WordUpdate, half: _Half, *, limits: bool) -> None:
        """What matters waits for these words, unless they are talk that goes on and on."""
        name = update.utterance
        self._held = {**self._held, name: update}
        talks_on = half.others and self._desk.now() >= half.began + TALKS_ON_S
        if update.final or limits or not talks_on:
            self._desk.overhears |= {name}
        else:
            self._desk.overhears -= {name}
            self._desk.stir()

    def has_choice(self, name: str) -> bool:
        """Whether a sentence can mean several things, because there is a task that it is no part of."""
        request = self._desk.request
        others = request is not None and any(one.name != name for one in request.sentences)
        return others or bool(self._desk.left)

    def _asks_sense(self, judge: Addressee, update: m.WordUpdate, *, stops: bool) -> None:
        """These words count. If they can mean several things, the work stands still until it is known."""
        name, request = update.utterance, self._desk.request
        if not update.final or not self.has_choice(name):
            return
        asked = request.question if request is not None else ""
        self._halves = {
            **self._halves, name: _Half(self._desk.now(), asked, final=True, sure=True, stops=stops)
        }  # fmt: skip
        self._desk.unproven |= {name}
        self._ask(judge, update)

    def give_finished(self) -> None:
        """Other words count at once. Those that were finished before them count too, in their order.

        What they mean is still judged, and is applied when it is their turn.
        """
        for name, update in tuple(self._held.items()):
            if not update.final or name not in self._held:
                continue
            half = self._halves[name]
            self._held = {one: words for one, words in self._held.items() if one != name}
            self._halves = {**self._halves, name: replace(half, sure=True)}
            self._ours |= {name}
            self._desk.overhears -= {name}
            self._desk.unproven |= {name}
            self._takes(update, half.asked)
        self._give_agreed()

    def is_others(self, name: str) -> bool:
        """Whether the first half of a sentence that is being judged was for somebody else."""
        return name in self._halves and self._halves[name].others

    def drop(self, name: str) -> None:
        """This sentence is dealt with."""
        if self._judge is not None:
            self._judge.drop(name)
        self._forget(name)

    def close(self) -> None:
        """The request is over. Only a finished sentence that is being judged can still begin a new one."""
        waiting = {name: one for name, one in self._held.items() if one.final}
        for name in {*self._held, *self._desk.unproven} - set(waiting):
            self.drop(name)
        self._ours = frozenset()
        if waiting:  # what they waited for is gone, and the end of the request comes first
            asyncio.get_running_loop().call_soon(self._give_agreed)

    def release(self) -> None:
        """Nobody can judge any more. What was said to its end counts, in doubt, and "never mind" ends it."""
        self.give_finished()
        for name, half in tuple(self._halves.items()):
            if half.found is not None and name in self._halves:
                self._gives(name)
            elif name in self._desk.unproven:
                self._proves(name)
                if half.stops:
                    self._means(name, Change(Does.DROP))
        for name in tuple(self._desk.unproven):
            self._proves(name)
        if self._judge is not None:
            self._judge.forget()

    def forget(self) -> None:
        """Nothing that is being judged counts any more."""
        for name in {*self._held, *self._desk.unproven}:
            self.drop(name)
        self._ours = frozenset()

    # ---- the judgement ---------------------------------------------------------------------------

    def _room_talks(self) -> bool:
        return self._others_spoke is not None and self._desk.now() < self._others_spoke + ROOM_TALKS_S

    def _ask(self, judge: Addressee, update: m.WordUpdate, *, thinker: ActionModel | None = None) -> None:
        name, words = update.utterance, len(plain(update.text).split())
        half = self._halves[name]
        if not update.final:
            if name in judge.open or words < (half.words + MORE_WORDS if half.words else SOME_WORDS):
                return
            half = replace(half, words=words)
        left = self._desk.left
        self._halves = {**self._halves, name: replace(half, tasks=tuple(one.id for one in left))}
        scene, final = self._scene(update), update.final
        judge.ask(name, about(scene, thinker=thinker), lambda found: self._settle(update, found, final))

    def _scene(self, update: m.WordUpdate) -> Scene:
        desk, last = self._desk, self._desk.past[-1] if self._desk.past else None
        request = desk.request
        others = [one for one in request.sentences if one.name != update.utterance] if request else []
        known, maybe = (
            ". ".join(one.text for one in others if (one.name in desk.unproven) is unproven)
            for unproven in (False, True)
        )
        said = request.question if request is not None else ""
        if not said and last is not None and request is None:
            said = last.told
        return Scene(
            update.text, known, last.asked if last is not None else "", said,
            desk.overheard, goal=request.goal if request else "", done=_how_far(request),
            others=tuple(one.name for one in desk.left), talk=desk.talk, maybe=maybe,
        )  # fmt: skip

    def _settle(self, update: m.WordUpdate, found: Understood, final: bool) -> None:
        """A judgement came. Half a sentence can prove that it is for us, but never that it is not."""
        name = update.utterance
        half = self._halves.get(name)
        if half is None:
            return
        meant = Meant.ME if half.sure else found.meant
        if meant is Meant.UNSURE and is_side_talk(update.text):
            meant = Meant.OTHER
        if meant is Meant.OTHER and final:
            self._was_for_others(name, update.text)
        elif final and self._thinks_again(update, half, found):
            return
        elif final:
            self._halves = {**self._halves, name: replace(half, others=False, found=found)}
        elif name not in self._held:
            if meant is Meant.ME:
                self._proves(name)
        else:
            goes_on = meant is Meant.ME and found.does in (None, Does.ADD, Does.FIX)
            others = meant is Meant.OTHER
            self._halves = {**self._halves, name: replace(half, agreed=goes_on, others=others)}
        self._give_agreed()
        self._desk.stir()

    def _was_for_others(self, name: str, words: str) -> None:
        self._others_spoke = self._desk.now()
        self._desk.overheard = (*self._desk.overheard, words)[-KEEP_ASIDE:]
        self._forget(name)
        self._drops(name)
        if (request := self._desk.request) is not None and may_limit(words):
            self._desk.request = request.overhears(words)

    def _thinks_again(self, update: m.WordUpdate, half: _Half, found: Understood) -> bool:
        """Whether words that can be meant in two ways are asked about once more, with time to think."""
        if found.does is not Does.DOUBT or half.thought or half.stops:
            return False
        if self._thinker is None or self._judge is None:
            return False
        self._halves = {**self._halves, update.utterance: replace(half, thought=True)}
        self._ask(self._judge, update, thinker=self._thinker)
        return True

    def _give_agreed(self) -> None:
        """Lets the sentences count that are judged, in the order in which they were said."""
        for name in tuple(self._halves):
            half = self._halves.get(name)
            if half is None:
                continue  # one before it has ended the request
            if half.found is None and not half.agreed:
                if half.final:
                    return  # it may still change what those after it mean
                continue
            self._gives(name)

    def _gives(self, name: str) -> None:
        half, update = self._halves[name], self._held.get(name)
        self._proves(name)
        if update is not None:
            self._takes(update, half.asked)
        if half.found is not None and (change := _change(half, half.found)) is not None:
            self._means(name, change)

    def _proves(self, name: str) -> None:
        self.drop(name)
        self._ours |= {name}
        self._others_spoke = None  # whoever speaks to us now probably goes on with that

    def _forget(self, name: str) -> None:
        self._held = {one: update for one, update in self._held.items() if one != name}
        self._halves = {one: half for one, half in self._halves.items() if one != name}
        self._desk.unproven -= {name}
        self._desk.overhears -= {name}
        self._desk.stir()


def _change(half: _Half, found: Understood) -> Change | None:
    """What it does to the work, or ``None`` if nobody knows more than that it counts."""
    does = found.does if found.meant is Meant.ME else None
    if half.stops and does not in (Does.ADD, Does.FIX):
        return Change(Does.DROP)
    if half.stops:
        return Change(Does.FIX, goal=found.goal, wary=True)
    if half.thought and does is None:
        return Change(Does.DOUBT)
    if does in (Does.BACK, Does.DROP) and (found.number or does is Does.BACK):
        number = found.number or (1 if len(half.tasks) == 1 else 0)
        if not 0 < number <= len(half.tasks):
            return None  # it names no task, so nothing is left or ended because of it
        return Change(does, half.tasks[number - 1], found.goal)
    return Change(does, goal=found.goal) if does is not None else None


def _how_far(request: Request | None) -> str:
    if request is None or not request.inputs:
        return "nothing was done yet" if request is not None else ""
    apps = [one.action.app for one in request.inputs if one.action.app]
    app = f", in {quoted(apps[-1])}" if apps else ""
    return f"{len(request.inputs)} steps{app}, the last one: {describe(request.inputs[-1].action)}"


def _counts_at_once(update: m.WordUpdate, asked: str) -> bool:
    """Whether words that may stop something are short, or are about the same thing as the request.

    Long talk begins short too: "did you just". So that counts only at the end of the sentence.
    """
    if update.final and len(plain(update.text).split()) <= FEW_WORDS:
        return True
    names = {word for word in without_limits(update.text).split() if len(word) >= LONG_WORD}
    return bool(names & set(plain(asked).split()))
