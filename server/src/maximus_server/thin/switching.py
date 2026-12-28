"""Moves the work from one task to another, once it is known what the person means.

For the device it stays one request with another title. Its numbers, steps and answers go on as before, and
what was on its way is taken back like after any correction.

A task that is left keeps all that is known of it. What the person forbade there holds until they are done
with it. What they allowed there does not come back with it: a serious step is asked about once more.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from .. import refusals
from ..guiding import Mode
from ..prompt import quoted
from ..unsettled import goes_on
from .desk import KEEP_GOALS, Desk
from .meaning import Does
from .request import Goal, Request, Sentence
from .telling import Teller, short_title

log = logging.getLogger("maximus.thin")

LEFT = "I have put this aside: {left}. Tell me if you want to go back to it."
BACK = "I am going back to this: {goal}."
DROPPED = "All right, I will leave this: {goal}."
#: Without any words of the tasks in it, a "yes" to this could seem to allow something.
WHICH = "Shall I leave what I was doing, and do this instead?"
GO_ON = "The person asks you to go on with the earlier request. Do not repeat what is done."
TAKEN_UP = (
    "The person went on to something else, and now comes back to this task. The screen may have changed. "
    "Do not repeat what is done."
)


@dataclass(frozen=True)
class Change:
    """What a sentence does to the work. ``task`` is the id of the task it is about, if not the open one."""

    does: Does
    task: str = ""
    goal: str = ""
    wary: bool = False  #: It sounded like the end of the work. So what was allowed before needs a new yes.


class Switch:
    """Carries out such a change. The sentence is part of the request already."""

    def __init__(
        self, desk: Desk, teller: Teller, *, rests: Callable[[], None], ended: Callable[[str], None]
    ):
        self._desk, self._teller = desk, teller
        self._rests, self._ended = rests, ended  # ends what is thought about beside the work, and the request
        self._torn = ""  #: A sentence of which nobody knows yet whether it is another task.

    def means(self, name: str, change: Change) -> None:
        """It is known now what this sentence means."""
        desk, request = self._desk, self._desk.request
        if request is None or all(one.name != name for one in request.sentences):
            return  # what it was about is over
        goal = next((one for one in desk.left if one.id == change.task), None)
        match change.does:
            case Does.NEW:
                self._begins(self._with_torn(name), change.goal)
            case Does.BACK if goal is not None:
                self._goes_back(name, goal, change.goal)
            case Does.DROP if goal is not None:
                self._forgets(name, goal)
            case Does.DROP if not change.task:
                self._drops(name)
            case Does.DOUBT if self._is_more(name):
                self._asks(name)
            case _:
                self._goes_on(change)

    def is_torn(self) -> bool:
        """Whether the person was asked if they mean another task."""
        request = self._desk.request
        return request is not None and request.state == "asking" and request.question == WHICH

    def answers(self, *, yes: bool) -> None:
        """They said nothing but yes or no to that. It allows nothing, so it is no part of the request."""
        name, request = self._torn, self._desk.request
        self._torn = ""
        if request is None:
            return
        self._desk.request = replace(request, state="working", question="", version=request.version + 1)
        if yes and any(one.name == name for one in request.sentences):
            self._begins((name,), "")
            return
        self._teller.tell()
        self._desk.start()

    # ---- the changes -----------------------------------------------------------------------------

    def _with_torn(self, name: str) -> tuple[str, ...]:
        """With the sentence that the person was asked about, if this one is the answer."""
        torn, self._torn = self._torn, ""
        request = self._desk.request
        answers = request is not None and any(
            one.name == name and one.about == WHICH for one in request.sentences
        )
        return (torn, name) if torn and answers else (name,)

    def _is_more(self, name: str) -> bool:
        """Whether the request is about more than this sentence."""
        request = self._desk.request
        return request is not None and any(one.name != name for one in request.sentences)

    def _goes_on(self, change: Change) -> None:
        """The words belong to the open task."""
        request = self._desk.request
        if request is None:
            return
        fixes = change.does is Does.FIX and bool(request.inputs)
        goal = change.goal or request.goal
        sentences = tuple(replace(one, old=one.old or change.wary) for one in request.sentences)
        self._desk.request = replace(
            request, sentences=sentences, goal=goal, understood=True, wants_time=request.wants_time or fixes
        )
        if fixes:
            self._desk.restart("fixed")

    def _begins(self, names: Sequence[str], goal: str) -> None:
        """Another task. The open one is put aside, if there is one besides these words."""
        request = self._desk.request
        if request is None:
            return
        old, moving = _parted(request, names)
        if not old.sentences:
            self._desk.request = replace(request, goal=goal, understood=True)
            return
        self._leaves(old, aside=True)
        self._desk.request = _fresh(request, moving, goal)
        self._announce("switched", LEFT.format(left=quoted(short_title(old.goal or old.text))))

    def _goes_back(self, name: str, goal: Goal, words: str) -> None:
        """An earlier task. The open one is put aside."""
        request = self._desk.request
        if request is None:
            return
        old, moving = _parted(request, (name,))
        # Only a plain "go on" or the same words again allow what was allowed. That goes by the words alone.
        newest = goal is self._desk.goals[-1] and not goal.aside
        again = newest and any(one.name == name and goes_on(one.text, [goal.text]) for one in moving)
        if old.sentences:
            self._leaves(old, aside=True)
        self._desk.takes_up(goal, request.id)
        self._desk.request = merged(_fresh(request, moving, words or goal.goal), goal, old=not again)
        self._announce("back", BACK.format(goal=quoted(short_title(goal.name))))

    def _forgets(self, name: str, goal: Goal) -> None:
        """The person does not want one of the earlier tasks any more. What they forbade there still holds."""
        desk, request = self._desk, self._desk.request
        if request is None:
            return
        desk.goals = tuple(replace(one, dropped=True) if one is goal else one for one in desk.goals)
        self._teller.say(DROPPED.format(goal=quoted(short_title(goal.name))))
        if self._is_more(name):
            # The sentence stays, since it may forbid something here. "Leave the send thing" allows nothing.
            kept = tuple(replace(one, old=one.old or one.name == name) for one in request.sentences)
            desk.request = replace(request, sentences=kept, understood=True)
            return
        if refusals.still_refused(request.meant):
            forbids = Goal(desk.ids.task(), request.sentences, (), (), aside=True, dropped=True)
            desk.goals = (*desk.goals, forbids)[-KEEP_GOALS:]
        self._ended("settled")

    def _drops(self, name: str) -> None:
        """The person does not want the open task any more. What they have said since is something else."""
        request = self._desk.request
        if request is None:
            return
        at = next(n for n, one in enumerate(request.sentences) if one.name == name)
        since = tuple(one.name for one in request.sentences[at + 1 :])
        if not since:
            self._ended("abandoned")
            return
        old, moving = _parted(request, since)
        self._leaves(old, aside=False)
        self._desk.request = _fresh(request, moving, "")
        self._announce("switched", "")

    def _asks(self, name: str) -> None:
        """Even with some thought it can be meant in two ways. Then only the person knows."""
        request = self._desk.request
        if request is None:
            return
        self._torn = name
        self._desk.request = replace(request, question=WHICH, understood=True)
        self._teller.tell("asking")
        self._teller.say(WHICH)
        self._desk.counters["asked_person"] += 1
        self._desk.restart("torn")

    def _leaves(self, old: Request, *, aside: bool) -> None:
        self._rests()
        self._desk.lose_results()
        now = self._desk.request
        steps = now.steps if now is not None else old.steps  # with those whose results nobody will hear
        self._desk.leaves(replace(old, steps=steps), aside=aside)

    def _announce(self, why: str, text: str) -> None:
        log.info("the work goes on with another task (%s), %d were left", why, len(self._desk.left))
        self._teller.tell()
        self._teller.say(text)
        self._desk.restart(why)


def _parted(request: Request, names: Sequence[str]) -> tuple[Request, tuple[Sentence, ...]]:
    """The request without these sentences, and the sentences. What was said after the last goes with them."""
    known = [one.name for one in request.sentences]
    since = known[known.index(names[-1]) :]
    moving = tuple(one for one in request.sentences if one.name in names or one.name in since)
    return replace(request, sentences=tuple(one for one in request.sentences if one not in moving)), moving


def _fresh(request: Request, sentences: tuple[Sentence, ...], goal: str) -> Request:
    """Another task under the number that the device knows. They answer no question of the one before."""
    return Request(
        request.id, tuple(replace(one, about="") for one in sentences), rev=request.rev + 1,
        state="working", announced=request.announced, version=request.version + 1, goal=goal, understood=True,
    )  # fmt: skip


def merged(request: Request, goal: Goal, *, old: bool = False) -> Request:
    """The request with all that is known of an earlier one. ``old``: what was allowed then is over."""
    mode = request.said_mode if request.mode is not Mode.DO else None
    before = tuple(replace(one, old=one.old or old) for one in goal.sentences)
    return replace(
        request, sentences=(*before, *request.sentences), steps=goal.steps, kept=goal.kept,
        said_mode=mode, version=request.version + 1,
    ).noted(TAKEN_UP if old else GO_ON)  # fmt: skip
