"""One question to the model: what the person wants, what was done, and what the screen shows now.

Each question stands alone. So nothing grows, nothing has to be shortened, and what the model reads is always
how things are now. What comes from the screen is in quotes, so that it cannot look like words of the person.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from ..controls import Controls
from ..conversation import Conversation, Part, Picture
from ..prompt import quoted
from ..refusals import is_yes
from ..seeing import Frame
from ..tasks import describe, is_again
from .cells import by_table
from .past import Past, told_of
from .request import Pointed, Request, Sentence, Step

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
#: So many of the last steps are told one by one.
STEPS = 14
#: For an answer that may take longer.
TIME = (
    "You have time to think now. Look at what went wrong above and why, at what the person really means, and "
    "at the picture. Then answer in the same lines as always, with a step that is better than those before."
)
NEARBY = (
    "Somebody nearby said {words}. That was probably not for you. But if it can mean that the person wants "
    "something else or wants to stop, ask them before you go on."
)
PLAN = "A plan for it, from an earlier look. Where the screen shows something else, go by the screen:"
GOAL = "In short, as it was understood: {goal}. If that differs from their own words, go by their words."
AGAIN = "You have now done this {times} times in a row, and nothing on the screen changed. Do something else."
_NOT_DONE = {
    "stale": "not done, because the screen or the control was not as expected any more{why}",
    "denied": "the person said no. Do not do it again or in another way",
    "refused": "not allowed or not possible{why}. Do not try the same again",
    "cancelled": "not done, it was taken back",
    "failed": "it did not work{why}",
    "unknown": "nobody knows whether it was done. Look at the picture before you do anything like it",
}


_ONE_WORD = re.compile(r"\w{1,40}")
#: Why the device refused a step at that place, in words that say what to do about it.
_PLACES = {
    "own_controls": "not done, because Maximus's own window is in front. Bring the right app there first",
    "takes_no_text": "not typed, because what has the keyboard takes no text. Click the field first",
    "tab_leaves_the_field": "not typed in one piece, because a tab leaves this field. It goes cell by cell",
}


def _reason(text: str) -> str:
    """A reason of the device is one word. Anything else could hold words from the screen."""
    return text if _ONE_WORD.fullmatch(text) else quoted(text)


def outcome(step: Step) -> str:
    """What came of a step, for the model."""
    if step.runs:
        return "still running"
    if step.status == "refused" and step.reason in _PLACES:
        return _PLACES[step.reason]
    if step.status != "done":
        return _NOT_DONE.get(step.status, step.status).format(
            why=f" ({_reason(step.reason)})" if step.reason else ""
        )
    if step.action.draws:
        return "shown"
    if step.astray:
        return "it went out, but no text field had the keyboard. Click the field first"
    hit = ""
    if step.hit is not None and step.action.target is not None and step.hit.label != step.action.target.label:
        hit = f" to {quoted(step.hit.role)} {quoted(step.hit.label)}"
    if step.empty:
        hit += ", but the field does not seem to hold the text. Look at the picture before you type it again"
    if step.moved is None:
        return f"done{hit}"
    return f"done{hit}, " + ("and the screen changed" if step.moved else "but nothing on the screen changed")


def _run(run: Sequence[Step]) -> str:
    """One step, or a table that went in cell by cell."""
    if len(run) == 1:
        return _step(run[0])
    cells = [one.action.text or "" for one in run if one.action.kind == "type"]
    ends = f", from {quoted(cells[0])} to {quoted(cells[-1])}" if cells else ""
    return f"- a table, cell by cell, {len(cells)} filled{ends}: {outcome(run[-1])}"


def _step(step: Step) -> str:
    if step.action.kind == "note" and step.action.x is None:
        return f"- you said {quoted(step.action.text or '')}"
    return f"- {describe(step.action)}: {outcome(step)}"


def repeats(steps: Sequence[Step]) -> int:
    """How often the last step came in a row without any change on the screen."""
    count, last = 0, steps[-1] if steps else None
    for step in reversed(steps):
        if (
            last is None
            or not step.worked
            or step.moved is not False
            or not is_again(step.action, last.action)
        ):
            break
        count += 1
    return count


def _sentence(one: Sentence, *, is_new: bool = False) -> str:
    how = "typed" if one.typed else "heard (finished)" if one.final else "heard (still speaking)"
    how = f"new, {how}" if is_new else how
    if not one.about:
        return f"{how}: {quoted(one.text)}"
    answer = " That is a yes." if is_yes(one.text, asked=True) else ""
    return f"you asked: {quoted(one.about)}, and they answered, {how}: {quoted(one.text)}.{answer}"


def _pointed(one: Pointed) -> str:
    return f'At "{one.word}" the person pointed at {one.x} {one.y} in picture {one.frame.number}.'


def on_the_day(today: date | None) -> str:
    """The date, for "last year" and "next Friday". It is that of the server, in English on any computer."""
    day = today or date.today()
    return f"Today is {DAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]} {day.year}."


def _sentences(request: Request) -> list[str]:
    """What was said. What the model has not judged yet is marked, because it may be for somebody else."""
    is_old = [one.typed or one.name in request.taken for one in request.sentences]
    return [
        _sentence(one, is_new=any(is_old) and not old)
        for one, old in zip(request.sentences, is_old, strict=True)
    ]


def _text(request: Request, past: Sequence[Past], today: date | None) -> str:
    lines = [on_the_day(today), *told_of(past)]
    lines += ["What the person wants:", *_sentences(request), *map(_pointed, request.pointed)]
    lines += [GOAL.format(goal=quoted(request.goal))] if request.goal else []
    if request.mode_is_known:
        lines.append(f"The mode of this request is {request.mode.value}.")
    lines += [NEARBY.format(words=quoted(one)) for one in request.nearby]
    if request.outline:
        lines += [PLAN, *(f"- {quoted(one)}" for one in request.outline)]
    lines += [f"You noted: {quoted(one)}" for one in request.kept]
    if request.steps:
        runs = by_table(request.steps)
        left_out = sum(map(len, runs[:-STEPS]))
        lines.append("What was done so far:" + (f" ({left_out} earlier steps, then)" if left_out > 0 else ""))
        lines += map(_run, runs[-STEPS:])
    if (times := repeats(request.inputs)) > 1:
        lines.append(AGAIN.format(times=times))
    lines += [f"Note: {one}" for one in request.notes]
    if request.speaking:
        lines.append("They are still speaking. Do what is clear already, or answer wait.")
    return "\n".join(lines)


def compose(
    begin: Conversation,
    request: Request,
    past: Sequence[Past],
    frame: Frame,
    controls: Controls | None,
    *,
    today: date | None = None,
    time: bool = False,
) -> Conversation:
    """The rules, and one message with all that counts now. ``time`` says that it may think."""
    older = {one.frame.number: one.frame for one in request.pointed if one.frame.number != frame.number}
    parts: list[Part] = [_text(request, past, today)]
    for one in older.values():
        parts += [f"picture {one.number}, from when they spoke:", _shown(one)]
    if controls is not None and controls.items:
        parts.append(controls)
    parts += [TIME] if time else []
    parts += [f"picture {frame.number}, how the screen looks now. What is the next step?", _shown(frame)]
    return begin.add("user", *parts)


def _shown(frame: Frame) -> Picture:
    return Picture(frame.number, frame.media_type, frame.data)
