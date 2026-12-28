"""Lets a made-up model name controls as a real one is told to: by the references in its question.

The simulators keep their steps with places and names, because those say what is right. What their models
write goes through here, so that the server has to resolve it. Without a list, nothing changes.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation
from maximus_server.lines import BadLine, parse_line, spell_out
from maximus_server.messages import Action
from maximus_server.prompt import quoted

_CLICKS = {"click": "click", "double_click": "double", "right_click": "right"}
_DRAWS = ("point", "highlight", "circle")


def targets(lines: Iterable[str]) -> tuple[Control, ...]:
    """The controls that these steps use, once for each place, as a device would list them."""
    found: dict[tuple[int, int], Control] = {}
    for line in lines:
        action = parse_line(line).action
        if action is not None and action.target is not None and action.x is not None and action.y is not None:
            where = (action.x, action.y)
            found.setdefault(where, Control(action.target.label, action.target.role, *where))
    return tuple(found.values())


def listed(conversation: Conversation) -> dict[str, Control]:
    """Every control in a conversation by its reference, as its newest list has it."""
    lists = (p for message in conversation.messages for p in message.parts if isinstance(p, Controls))
    return {control.ref: control for one in lists for control in one.items if control.ref}


def newest(conversation: Conversation) -> dict[str, Control]:
    """The same for the newest list alone. A model takes a reference from there."""
    lists = [p for message in conversation.messages for p in message.parts if isinstance(p, Controls)]
    return {control.ref: control for control in lists[-1].items if control.ref} if lists else {}


def in_short(answer: str, known: Mapping[str, Control]) -> str:
    """The same answer with a reference wherever there is one."""
    return "\n".join(_short(line, known) for line in answer.split("\n"))


def in_full(answer: str, known: Mapping[str, Control]) -> str:
    """The other way round. A line that cannot be read stays."""
    return "\n".join(_full(line, known) for line in answer.split("\n"))


def _full(line: str, known: Mapping[str, Control]) -> str:
    def find(ref: str) -> Control:
        if ref not in known:
            raise BadLine("unknown_reference")
        return known[ref]

    try:
        return spell_out(line, find)
    except BadLine:
        return line


def _short(line: str, known: Mapping[str, Control]) -> str:
    try:
        action = parse_line(line).action
    except BadLine:
        return line
    ref = None if action is None else _reference(action, known)
    if action is None or ref is None:
        return line
    text = [] if action.text is None else [quoted(action.text)]
    return " ".join([_CLICKS.get(action.kind, action.kind), ref, *text])


def _reference(action: Action, known: Mapping[str, Control]) -> str | None:
    """The reference that means just this. A field has no place in its line, so its name must be unique."""
    target = action.target
    if action.kind in _CLICKS and target is not None:
        where = (target.label, target.role, action.x, action.y)
        found = [ref for ref, c in known.items() if (c.label, _word(c), c.x, c.y) == where]
    elif action.kind == "type" and target is not None:
        found = [ref for ref, c in known.items() if (c.label, _word(c)) == (target.label, target.role)]
    elif action.kind in _DRAWS and action.w is None:
        found = [ref for ref, c in known.items() if (c.x, c.y) == (action.x, action.y)]
    else:
        return None
    return found[0] if len(found) == 1 else None


def _word(control: Control) -> str:
    return control.role.replace(" ", "_")
