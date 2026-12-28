"""Which steps may go out. The device has its own rules behind these, and asks the person about serious steps.

Everything here is pure: it takes the request and what is blocked, and says what is to be done with a step.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum

from .. import guiding, intent, refusals
from ..controls import Control
from ..harmless import only_moves_around
from ..messages import Action
from ..rules import needs_finished_speech
from ..tasks import could_not, describe, hits_the_same, is_again, only_selects, presses_again, same_place
from ..unsaid import changes_little
from .request import NOT_SURE, Request, Step

KEEP = 20
#: The device refused these because of what had the keyboard or lay there then. It looks again each time.
_BECAUSE_OF_THE_PLACE = frozenset({"own_controls", "takes_no_text", "tab_leaves_the_field"})
#: Results after which nobody can say that a serious step did not run.
_MAY_HAVE_RUN = frozenset({"unknown", "failed"})
#: Results after which a text is certainly not in its field.
_NOT_THERE = frozenset({"stale", "denied", "refused", "cancelled", "failed"})


class Why(Enum):
    """Why a step must not come again by itself, and how long that holds."""

    RAN = "it may have run"  # until the person says that it shall run again
    DENIED = "the person said no"  # until they ask for it
    REFUSED = "the device refused it"  # in this request. It judges again in the next one
    PLACE = "the device refused it there"  # until another step has worked


@dataclass(frozen=True)
class Block:
    """A step that must not come again by itself, in this request or a later one."""

    action: Action
    why: Why
    heard: int  #: How many sentences there were at that time. Only later ones can lift it.
    request: str  #: The id of that request.
    step: str  #: The id of the step.
    tried: int = 0  #: How often the model wrote it again since.

    @property
    def question(self) -> str:
        """What the person is asked before it is done again."""
        what = could_not(self.action)
        return f"I may have done this already, and could not tell: {what}. Shall I do it again?"


@dataclass(frozen=True)
class Verdict:
    """What to do with a step. ``why`` is for the model, ``ask`` for the person, ``fail`` ends it."""

    why: str = ""
    ask: str = ""
    fail: str = ""
    rule: str = ""  #: A word for the log.
    instead: Action | None = None  #: What is shown in its place.
    block: Block | None = None

    @property
    def goes(self) -> bool:
        """Whether it may be sent."""
        return not (self.why or self.ask or self.fail)


GOES = Verdict()
#: How a doubt is kept about a step that was only asked for before something else came in between.
OLD = "old "


def is_harmless(action: Action, controls: Sequence[Control]) -> bool:
    """Whether a step may start before the sentence is finished."""
    return only_moves_around(action, tuple(controls))


def is_serious(step: Step) -> bool:
    """Whether a step may have sent or ended something. If the device does not say, then in doubt it did."""
    if step.serious is not None:
        return step.serious
    action = step.action
    if only_moves_around(action) or (action.keys is not None and only_selects(action)):
        return False
    return action.kind != "type" or needs_finished_speech(action)


def block_after(step: Step, request: Request) -> Block | None:
    """What must not be tried again because of this result."""
    why = None
    if step.status == "refused":
        why = Why.PLACE if step.reason in _BECAUSE_OF_THE_PLACE else Why.REFUSED
    elif step.status == "denied":
        why = Why.DENIED
    elif step.status in _MAY_HAVE_RUN and is_serious(step):
        why = Why.RAN
    return Block(step.action, why, len(request.sentences), request.id, step.id) if why is not None else None


def judge(
    action: Action, request: Request, blocks: Sequence[Block], controls: Sequence[Control],
    *, allowed: frozenset[str] = frozenset(), earlier: Sequence[str] = (),
) -> Verdict:  # fmt: skip
    """Whether this step may go out now. ``earlier`` are the words of requests that were not finished."""
    return (
        _by_mode(action, request, tuple(controls))
        or _by_words(action, request, earlier)
        or _by_blocks(action, request, blocks)
        or _by_text(action, request)
        or _by_age(action, request, allowed)
        or _by_intent(action, request, controls, allowed)
        or _by_steps(action, request)
        or GOES
    )


def _by_mode(action: Action, request: Request, controls: tuple[Control, ...]) -> Verdict | None:
    """Show, help and watch change nothing."""
    if not request.mode_is_known and not guiding.may_go(action):
        if not request.modeless:
            return Verdict(guiding.MODE_MISSING, rule="mode_missing")
        if changes_little(action, controls):
            return None
        return Verdict(ask=f"{NOT_SURE}{describe(action)}. Shall I do it?", rule="mode")
    if guiding.permits(request.mode, action):
        return None
    why = {
        guiding.Mode.SHOW: guiding.ONLY_SHOWN,
        guiding.Mode.HELP: guiding.ONLY_HELPED,
        guiding.Mode.WATCH: guiding.ONLY_WATCHED,
    }[request.mode]
    shown = guiding.instead(request.mode, action)
    return Verdict(why + (guiding.POINTED if shown else ""), rule="only_shown", instead=shown)


def _by_words(action: Action, request: Request, earlier: Sequence[str]) -> Verdict | None:
    """What the person said not to do. A "no" of a request that did not end holds until they take it back."""
    before = refusals.for_later(refusals.still_refused([refusals.Said(text) for text in earlier]))
    if refusals.is_refused(action, refusals.still_refused(request.meant, before)):
        return Verdict("the person said not to do that. Leave it, and go on without it", rule="said_not_to")
    return None


def is_blocked_by(action: Action, block: Block, request: Request) -> bool:
    """Whether a step is the same as a blocked one, or does the same in another way."""
    if is_again(action, block.action) or presses_again(action, block.action):
        return True
    if refusals.does(action) & refusals.does(block.action):
        return True
    # Under another name it is still the same control, as long as nothing else has happened.
    here = block.request == request.id and not _works_after(block.step, request)
    return here and hits_the_same(replace(action, kind="click"), replace(block.action, kind="click"))


def is_lifted(block: Block, request: Request, *, newest: bool) -> bool:
    """Whether the person has asked for a blocked step since, or what was in its way is gone.

    A yes to nothing in particular is about no step. Only "try again" is, and then about the ``newest`` one.
    """
    ours = block.request == request.id
    if block.why in (Why.REFUSED, Why.PLACE) and not ours:
        return True
    if block.why is Why.PLACE and _works_after(block.step, request):
        return True
    return any(
        refusals.allows(
            block.action, one.text, question=one.about, ran=block.why is Why.RAN,
            latest=ours and newest and (bool(one.about) or refusals.says_again(one.text)),
        )
        for one in request.sentences[block.heard if ours else 0 :]
        if not one.old
    )  # fmt: skip


def held_back(action: Action, request: Request, blocks: Sequence[Block]) -> tuple[Block, ...]:
    """The blocks that this step would meet if nothing had lifted them."""
    return tuple(one for one in blocks if is_blocked_by(action, one, request))


def _works_after(step_id: str, request: Request) -> bool:
    """Whether another step has worked after this one."""
    at = next((n for n, one in enumerate(request.inputs) if one.id == step_id), -1)
    return any(one.worked for one in request.inputs[at + 1 :])


def _by_blocks(action: Action, request: Request, blocks: Sequence[Block]) -> Verdict | None:
    """What was turned down, or may have run already, does not come again by itself."""
    met = held_back(action, request, blocks)
    found = next((b for b in met if not is_lifted(b, request, newest=b is blocks[-1])), None)
    if found is None:
        return None
    if found.why is Why.RAN:
        return Verdict(ask=found.question, rule="may_have_run", block=found)
    if found.tried > 1:
        return Verdict(
            fail=f"I was not allowed to {could_not(found.action)}, so I have stopped.", rule="turned_down"
        )
    if found.tried:
        ask = f"I was not allowed to {could_not(found.action)}, so I left it. What should I do now?"
        return Verdict(ask=ask, rule="turned_down", block=found)
    why = "that was turned down. Do not try it again or in another way. Go on without it, or answer fail"
    return Verdict(why, rule="turned_down", block=found)


def _by_text(action: Action, request: Request) -> Verdict | None:
    """Enter after a text that is not there would send something else."""
    if "send" not in refusals.does(action):
        return None
    for step in reversed(request.inputs):
        if step.action.kind == "open_app" or step.heard < len(request.sentences):
            return None  # it is about something else by now
        if step.action.kind == "type":
            why = "the text before it did not arrive. Write the text first, or answer fail"
            return Verdict(why, rule="no_text") if step.status in _NOT_THERE else None
    return None


def _by_age(action: Action, request: Request, allowed: frozenset[str]) -> Verdict | None:
    """What was only asked for before the person went on to something else. They may not want it any more."""
    old = refusals.asked_for(refusals.Said(one.text) for one in request.sentences if one.old)
    due = sorted(refusals.does(action) & old & intent.SERIOUS - request.verbs)
    if not due or any(f"{OLD}{verb}" in allowed for verb in due):
        return None
    ask = f"You asked for this earlier: {could_not(action)}. Shall I do it now?"
    return Verdict(ask=ask, rule=f"intent {OLD}{due[0]}")


def _by_intent(
    action: Action, request: Request, controls: Sequence[Control], allowed: frozenset[str]
) -> Verdict | None:
    """What the words do not ask for, or only text on the screen does."""
    touched = tuple(s.action.target.label for s in request.inputs if s.action.target is not None)
    screen = tuple(one.label for one in controls)
    concern = intent.flag(action, intent.Asked(request.texts, request.verbs, screen, touched))
    if concern is None or concern.key in allowed or not intent.decide(concern, None):
        return None
    return Verdict(ask=concern.question, rule=f"intent {concern.key}")


def _by_steps(action: Action, request: Request) -> Verdict | None:
    """A serious step that ran comes again only for something new, or after a yes."""
    done = [one for one in request.inputs if one.status == "done"]
    at = next((n for n in reversed(range(len(done))) if same_place(done[n].action, action)), None)
    if at is None or not done[at].serious:
        return None
    before = [one.action for one in done[:at]]
    if any(not any(same_place(one.action, old) for old in before) for one in done[at + 1 :]):
        return None  # something new was written or chosen since
    block = Block(done[at].action, Why.RAN, done[at].heard, request.id, done[at].id)
    if is_lifted(block, request, newest=True):
        return None
    ask = f"I have done this already: {could_not(action)}. Shall I do it again?"
    return Verdict(ask=ask, rule="ran_already", block=block)


def remembered(blocks: Sequence[Block], new: Block) -> tuple[Block, ...]:
    """The blocks with a new one, or with a known one as it is now."""
    rest = tuple(one for one in blocks if one.action != new.action)
    return (*rest, new)[-KEEP:]


def moved(blocks: Sequence[Block], old: str, new: str) -> tuple[Block, ...]:
    """The blocks after a task has got another id."""
    return tuple(replace(one, request=new) if one.request == old else one for one in blocks)
