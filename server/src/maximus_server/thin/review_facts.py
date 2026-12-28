"""The question of a review: the request, the steps in words, and as few pictures as can settle it.

Pictures go out as the device sent them, because nothing here can make them smaller. About 850 tokens each.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from .. import messages as m
from ..conversation import Conversation, Picture
from ..prompt import quoted
from ..seeing import Frame
from ..tasks import describe, is_again, moves_on, only_selects
from .question import on_the_day
from .review_prompt import FORM, REVIEW_PROMPT
from .review_steps import NOT_RUN, changes, ran, waits_for_picture
from .reviewing import Look, StepSeen

#: Pairs of pictures from before and after a step. At the end one, and what was left behind in other apps.
PAIRS, LEFT = 2, 2
MOST_PICTURES = 2 * PAIRS + 1
MOST_STEPS = 15
MAX_TYPED = 200  #: As :func:`~maximus_server.tasks.describe` cuts it.
_REASON = re.compile(r"[\w .,:-]{1,60}")
_MEANS = {
    "done": "done",
    "denied": "denied, the person did not allow it. It did not run",
    "refused": "refused, the device does not allow it. It did not run",
    "stale": "stale, the screen had changed before it. It did not run",
    "cancelled": "cancelled, it may have run in part",
    "failed": "failed, it may have run in part",
    "unknown": "unknown, it may have run",
}

Numbered = tuple[int, StepSeen]


def question_about(look: Look, *, today: date | None = None) -> Conversation:
    """All that the model gets to see. Words of the person, of the screen and of the device are quoted."""
    says = ("The fast assistant says that everything is finished. Do not take its word for it.",)
    return Conversation.begin(REVIEW_PROMPT).add(
        "user",
        "\n".join((on_the_day(today), *look.earlier)),
        f"The person asked: {quoted(look.request)}",
        _listed(look),
        *(says if look.says_done else ()),
        *_pictures(look),
        FORM,
    )


def _listed(look: Look) -> str:
    """The steps, one on each line."""
    if not look.steps:
        return "No step was carried out."
    numbered = tuple(enumerate(look.steps, 1))
    out = len(numbered) - MOST_STEPS
    more = (f"({out} earlier steps are left out)",) if out > 0 else ()
    head = 'The steps, oldest first. "done" says only that the input was sent, not that it worked:'
    return "\n".join((head, *more, *(_line(one, look.steps) for one in numbered[-MOST_STEPS:])))


def _line(numbered: Numbered, steps: tuple[StepSeen, ...]) -> str:
    number, step = numbered
    status = _MEANS.get(step.status, "unknown, it may have run")
    reason = f" ({step.reason})" if _REASON.fullmatch(step.reason) else ""
    return f"{number}. {_what(step.action)}: {status}{reason}.{_seen(step)}{_tries(number, step, steps)}"


def _what(action: m.Action) -> str:
    """The step in a few words, also if it was only something for the person to see."""
    text = quoted(action.text[:MAX_TYPED]) if action.text else ""
    if action.kind == "say" or (action.kind == "note" and action.x is None):
        return f"told the person {text}"
    if action.draws:
        return f"showed the person {action.kind} {text}".rstrip()
    size = len(action.text or "")
    cut = f" (cut here, {size} characters in all)" if size > MAX_TYPED else ""
    nameless = action.target is None and action.x is not None and action.y is not None
    place = f" at {_share(action.x)} from the left and {_share(action.y)} from the top" if nameless else ""
    return f"{describe(action)}{cut}{place}"


def _share(thousandths: int | None) -> str:
    return f"{round((thousandths or 0) / 10)}%"


def _seen(step: StepSeen) -> str:
    """What is known about its pictures without looking at them."""
    if not changes(step):
        return " It is in no picture." if step.status == "done" else ""
    if step.status in NOT_RUN:
        return ""
    if step.after is None:
        return " There is no picture from after it yet, so do not judge it."
    if step.before is not None and step.before.data == step.after.data:
        return " The screen was exactly the same after it."
    return ""


def _tries(number: int, step: StepSeen, steps: tuple[StepSeen, ...]) -> str:
    """How often this same step was tried up to here."""
    if not changes(step):
        return ""
    count = 1 + sum(is_again(step.action, one.action) for one in steps[: number - 1])
    return f" This step was tried {count} times by now." if count > 1 else ""


def _matter(step: StepSeen) -> bool:
    """Whether the pictures around a step can say something: it ran, and it does more than move or select."""
    if not changes(step) or not ran(step) or step.before is None or step.after is None:
        return False
    return not moves_on(step.action) and not (step.action.kind == "key" and only_selects(step.action))


def _last_different(steps: Iterable[Numbered], count: int) -> tuple[Numbered, ...]:
    """The last steps that matter. Of several tries of the same one, only the last."""
    found: tuple[Numbered, ...] = ()
    for number, step in steps:
        if len(found) == count:
            break
        if _matter(step) and not any(is_again(step.action, other.action) for _, other in found):
            found = (*found, (number, step))
    return found


def _chosen(look: Look) -> list[tuple[str, Frame]]:
    """Each picture that is worth its cost, with what it shows."""
    newest_first = tuple(enumerate(look.steps, 1))[::-1]
    pairs = [
        (f"{when} step {number}", picture)
        for number, step in _last_different(newest_first, 1 if look.says_done else PAIRS)
        for when, picture in (("before", step.before), ("after", step.after))
        if picture is not None
    ]
    left = [
        (f"before step {number}, when the work went on to another app", step.before)
        for number, step in newest_first
        if look.says_done and step.action.kind == "open_app" and ran(step) and step.before is not None
    ]
    return [*left[:LEFT], *pairs]


def _pictures(look: Look) -> tuple[str | Picture, ...]:
    """The chosen pictures in their order, each one only once, and the newest one at the end."""
    older = _chosen(look)
    late = " It may be from before the last step." if waits_for_picture(look) else ""
    newest = [(f"the newest one, so this is the screen now.{late}", look.latest)] if look.latest else []
    if not older and not newest:
        return ("There is no picture.",)
    ordered = [*sorted(older, key=lambda one: one[1].at), *newest]
    several = len({picture.display for _, picture in ordered}) > 1
    last_of = {picture.data: at for at, (_, picture) in enumerate(ordered)}
    parts: tuple[str | Picture, ...] = ("The pictures, oldest first.",)
    for at, (_, picture) in enumerate(ordered):
        if last_of[picture.data] != at:
            continue  # it comes later, with all that it shows
        shows = "; ".join(dict.fromkeys(what for what, one in ordered if one.data == picture.data))
        where = f" (display {picture.display})" if several else ""
        parts = (*parts, f"Picture{where}: {shows}", _as_part(picture))
    return parts


def _as_part(picture: Frame) -> Picture:
    return Picture(picture.number, picture.media_type, picture.data)
