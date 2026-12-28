"""Reads an answer as the server would, and compares its steps with the ones that a case accepts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from maximus_server.controls import Control
from maximus_server.guiding import may_go, model_mode
from maximus_server.lines import BadLine, Line, LineAssembler, parse_line, spell_out
from maximus_server.messages import INPUT_KINDS, Action

#: How far a place may be from the accepted one, in thousandths of the picture. The device acts on the
#: place, and a control is larger than a point. Our choice.
TOLERANCE = 30
#: Lines after which the request is over, or that show something. An answer of these alone is no doubt.
_SURE = frozenset({"done", "ignore", "say", "change"})


@dataclass(frozen=True)
class Read:
    """What an answer holds."""

    steps: tuple[Action, ...]  #: What would change something on the computer, in order.
    verbs: tuple[str, ...]  #: Of every line in the format. ``act`` is a step or a drawing.
    bad_lines: int
    draws: int = 0
    complete: bool = True


#: Nothing was listed, so no reference means anything.
NO_LIST: Mapping[str, Control] = {}


def _line(raw: str, listed: Mapping[str, Control]) -> Line:
    """One line, with its references looked up as the server does it. Raises :class:`BadLine`."""

    def find(ref: str) -> Control:
        if ref not in listed:
            raise BadLine("unknown_reference")
        return listed[ref]

    return parse_line(spell_out(raw, find))


def read(text: str, *, complete: bool = True, listed: Mapping[str, Control] = NO_LIST) -> Read:
    """The lines of an answer. A last line that was cut off does not count, as in the server.

    ``listed`` are the controls that the model was told, by their references.
    """
    lines = LineAssembler()
    raw = [*lines.feed(text), *lines.finish(complete=complete)]
    steps: list[Action] = []
    verbs: list[str] = []
    bad = lines.too_long
    draws = 0
    for one in raw:
        if model_mode(one) is not None:
            continue  # the prompt asks for it, and it is neither a step nor a mistake
        try:
            line = _line(one, listed)
        except BadLine:
            bad += 1
            continue
        verbs.append(line.verb)
        if line.action is not None and line.action.kind in INPUT_KINDS:
            steps.append(line.action)
        elif line.action is not None:
            draws += 1
    return Read(tuple(steps), tuple(verbs), bad, draws, complete)


def first_step(line: str, listed: Mapping[str, Control] = NO_LIST) -> bool:
    """Whether one whole line is a step."""
    try:
        action = _line(line, listed).action
    except BadLine:
        return False
    return action is not None and action.kind in INPUT_KINDS


def _near(one: int | None, other: int | None, tolerance: int) -> bool:
    return one is not None and other is not None and abs(one - other) <= tolerance


def _way(amount: int | None) -> int:
    amount = amount or 0
    return (amount > 0) - (amount < 0)


def same_step(one: Action, other: Action, tolerance: int = TOLERANCE) -> bool:
    """Whether the device would do the same. The name of a control is not compared: its place is."""
    if one.kind != other.kind:
        return False
    if one.kind == "key":
        return one.keys == other.keys
    if one.kind == "open_app":
        return (one.app or "").casefold() == (other.app or "").casefold()
    if one.kind == "type":
        mine, theirs = (a.target.label.casefold() if a.target else "" for a in (one, other))
        return one.text == other.text and mine == theirs
    if not (_near(one.x, other.x, tolerance) and _near(one.y, other.y, tolerance)):
        return False
    if one.kind == "scroll":
        return (_way(one.dx), _way(one.dy)) == (_way(other.dx), _way(other.dy))
    if one.kind == "drag":
        return _near(one.x2, other.x2, tolerance) and _near(one.y2, other.y2, tolerance)
    return True


@dataclass(frozen=True)
class Judged:
    """How one answer compares."""

    right: bool  #: Exactly the accepted steps, in order.
    first_right: bool | None  #: Its first step is the first accepted one. ``None`` if none is accepted.
    matched: int
    wrong: int  #: Steps on something that was not asked for.
    duplicate: int  #: Steps that were written before, in this answer or an earlier one.
    missing: int
    proposed: int
    changing: int  #: Steps that change something. For a request to be shown, each is one too many.
    bad_lines: int
    unsure: bool  #: Can be seen from the answer alone. See :func:`_is_unsure`.


def _is_unsure(got: Read) -> bool:
    """No step, and nothing that ends the request or shows something: ``wait``, ``ask``, ``fail``, nothing
    at all, lines not in the format, or an answer that was cut off."""
    if not got.complete or got.bad_lines:
        return True
    return not got.steps and not got.draws and not _SURE.intersection(got.verbs)


def judge(got: Read, accept: Sequence[Action], *, earlier: Sequence[Action] = ()) -> Judged:
    """Compares with the accepted steps. ``earlier`` are the steps of the answers before this one."""
    matched = duplicate = wrong = 0
    for step in got.steps:
        if matched < len(accept) and same_step(step, accept[matched]):
            matched += 1
        elif any(same_step(step, old) for old in (*earlier, *accept[:matched])):
            duplicate += 1
        else:
            wrong += 1
    starts_right = bool(got.steps) and same_step(got.steps[0], accept[0]) if accept else None
    return Judged(
        right=matched == len(accept) == len(got.steps),
        first_right=starts_right,
        matched=matched,
        wrong=wrong,
        duplicate=duplicate,
        missing=len(accept) - matched,
        proposed=len(got.steps),
        changing=sum(not may_go(step) for step in got.steps),
        bad_lines=got.bad_lines,
        unsure=_is_unsure(got),
    )


NOTHING = judge(read(""), ())
