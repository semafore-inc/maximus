"""Reads a line of the model in the shapes that real models write, and completes what is missing.

What is missing comes from the list of the controls or from the last click, and never from a guess. A line
that cannot be completed safely goes back to the model with the reason.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from ..controls import Control
from ..lines import FAULTS, BadLine, Line, _split, parse_line
from ..messages import Action, Target
from ..tasks import SAME_PLACE, TABS, only_selects

#: So far from the middle of a control may a place be that means it, in thousandths.
NEAR = 25
#: Roles that take no text, so that a click on one says nothing about where a text goes.
_NO_FIELDS = frozenset(
    {"button", "link", "menu", "menu_item", "menu_bar_item", "tab", "checkbox", "radio_button", "switch"}
    | {"icon", "image", "row", "dock_item", "pop_up_button", "slider", "toggle"}
)
_KEY_NAMES = {
    "return": "enter", "escape": "esc", "command": "cmd", "control": "ctrl", "option": "alt", "opt": "alt",
    "del": "delete", "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "page_up": "pageup", "page_down": "pagedown", "spacebar": "space",
}  # fmt: skip
#: Keys that bring another place to the front, with cmd or ctrl. What follows is meant for that place.
_OPENING = frozenset({"t", "n", "l", "o", "space", "tab", "w"})
_WORD = re.compile(r"[A-Za-z]+")
_CLICKS = ("click", "double", "right")
_PLACE = re.compile(r"\d{1,4}")
_QUOTED_ROLE = re.compile(r'"[a-z_]{1,20}"')
#: What a line begins with that was meant as a step. After one that is dropped, the rest is not sent.
STEPS = frozenset({*_CLICKS, "drag", "scroll", "type", "key", "open"})

CLICK_FIRST = "nobody knows which field has the keyboard, so click the field first and then type"
NAME_IT = (
    'no single control of the list is at that place, so write click X Y ROLE "LABEL" with its visible name'
)


class Unread(ValueError):
    """A line that cannot be sent. The text is for the model, and ``reason`` is for the log."""

    def __init__(self, tell: str, reason: str) -> None:
        super().__init__(tell)
        self.reason = reason


@dataclass(frozen=True)
class Focus:
    """Where the next text goes, as far as the steps so far tell."""

    clicked: Action | None = None
    #: The last step was a key. It may have selected something or opened a field, and a click would undo that.
    keyed: bool = False

    def after(self, action: Action) -> Focus:
        """The same after one more step."""
        if action.kind in ("click", "double_click"):
            return Focus(action)
        if action.draws or action.kind == "scroll":
            return self
        if action.kind == "type":
            return Focus(self.clicked)
        if action.keys is None:
            return Focus()
        stays = only_selects(action) and action.keys not in TABS
        return Focus(self.clicked if stays else None, keyed=True)

    def is_at(self, x: int, y: int) -> bool:
        """Whether the last click was there."""
        one = self.clicked
        if one is None or one.x is None or one.y is None:
            return False
        return max(abs(one.x - x), abs(one.y - y)) <= SAME_PLACE


@dataclass(frozen=True)
class Read:
    """What a line means: some steps in order, or another line."""

    actions: tuple[Action, ...] = ()
    line: Line | None = None


def opens_a_place(action: Action) -> bool:
    """Whether what follows is meant for something that has to show first, such as a new tab."""
    if action.kind == "open_app":
        return True
    keys = action.keys or ()
    return len(keys) > 1 and bool({"cmd", "ctrl"} & set(keys)) and keys[-1] in _OPENING


def verb_of(raw: str) -> str:
    """The first word of a line, without what a model puts around it, such as ``- `` or a colon."""
    found = _WORD.search(raw)
    return found[0].lower() if found is not None else ""


def read(raw: str, focus: Focus, controls: Sequence[Control], *, untargeted: bool) -> Read:
    """One line without references. ``untargeted`` says whether the device takes a text without a field."""
    try:
        verb, fields = _fields(raw)
        if verb == "type":
            return Read(_typed(fields, focus, controls, untargeted))
        line = parse_line(_completed(verb, fields, controls, raw))
    except BadLine as bad:
        raise Unread(FAULTS[bad.reason], bad.reason) from None
    return Read((line.action,)) if line.action is not None else Read(line=line)


def _fields(raw: str) -> tuple[str, list[str]]:
    verb, *fields = _split(raw.strip()) or [""]
    return verb.lower(), fields


def _completed(verb: str, fields: list[str], controls: Sequence[Control], raw: str) -> str:
    """The line in the strict form, if only something that we know is missing."""
    placed = len(fields) in (2, 3) and all(map(_PLACE.fullmatch, fields[:2]))
    if verb in _CLICKS and placed and (len(fields) == 2 or fields[2].startswith('"')):
        return f"{verb} {fields[0]} {fields[1]} {_name_at(fields, controls)}"
    if verb in _CLICKS and len(fields) == 4 and _QUOTED_ROLE.fullmatch(fields[2]):  # "tab" "Inbox"
        return f"{verb} {fields[0]} {fields[1]} {fields[2][1:-1]} {fields[3]}"
    if verb == "key" and fields:
        return f"key {_key(''.join(fields))}"
    if verb == "open" and fields and not fields[0].startswith('"'):
        return f"open {json.dumps(' '.join(fields), ensure_ascii=False)}"
    if verb == "wait" and fields and not fields[0].startswith('"'):
        return "wait"
    return f"{verb} {' '.join(fields)}" if verb != raw.split(maxsplit=1)[0] else raw.strip()


def _key(text: str) -> str:
    keys = [_KEY_NAMES.get(one, one) for one in text.strip('"').lower().split("+")]
    return "+".join(keys)


def _name_at(fields: list[str], controls: Sequence[Control]) -> str:
    """The role and name of the control at this place. A name that the model gives is kept as it is."""
    x, y = int(fields[0]), int(fields[1])
    label = _text(fields[2]) if len(fields) == 3 else None
    found = control_at(x, y, controls, label)
    if found is not None:
        return _spelled(_target(found))
    if label is None:
        raise Unread(NAME_IT, "no_name")
    return _spelled(Target(label, "control"))


def control_at(x: int, y: int, controls: Sequence[Control], label: str | None = None) -> Control | None:
    """The only control near a place, or the only one there with this name."""
    near = [one for one in controls if max(abs(one.x - x), abs(one.y - y)) <= NEAR]
    if label is not None:
        near = [one for one in near if one.label.casefold() == label.casefold()]
    return near[0] if len(near) == 1 else None


def _target(control: Control) -> Target:
    return Target(control.label, control.role.replace(" ", "_"))


def _spelled(target: Target) -> str:
    return f"{target.role} {json.dumps(target.label, ensure_ascii=False)}"


def _text(token: str) -> str:
    try:
        return str(json.loads(token))
    except ValueError:
        raise BadLine("bad_text") from None


# ---- a text -------------------------------------------------------------------------------------------


def _typed(
    fields: list[str], focus: Focus, controls: Sequence[Control], untargeted: bool
) -> tuple[Action, ...]:
    """The steps for a text: a click on its field first, if that is not where the keyboard is."""
    placed = len(fields) >= 3 and all(map(_PLACE.fullmatch, fields[:2]))
    x, y = (int(fields[0]), int(fields[1])) if placed else (None, None)
    named, last = (fields[2:-1] if placed else fields[:-1]), fields[-1:]
    if not last or not last[0].startswith('"') or len(named) > 2:
        raise BadLine("wrong_fields")
    target = _named(named, x, y, controls)
    text = _checked(last[0], target)
    if x is None or y is None:
        return (_into(text, target, focus, untargeted),)
    here = focus.is_at(x, y)
    if here and focus.clicked is not None:
        return (_into(text, target or focus.clicked.target, focus, untargeted),)
    if focus.keyed:  # the device compares the field with the one that has the keyboard
        return (_into(text, target, focus, untargeted),)
    if target is None:
        raise Unread(NAME_IT, "no_name")
    click = parse_line(f"click {x} {y} {_spelled(target)}").action
    if click is None:
        raise BadLine("wrong_fields")
    return click, _into(text, target, Focus(click), untargeted)


def _named(named: list[str], x: int | None, y: int | None, controls: Sequence[Control]) -> Target | None:
    """The field that the line names, or the one of the list at its place."""
    if len(named) == 2:
        return Target(_text(named[1]), named[0])
    label = _text(named[0]) if named and named[0].startswith('"') else None
    if named and label is None:
        raise BadLine("wrong_fields")
    if x is not None and y is not None:
        found = control_at(x, y, controls, label)
        if found is not None:
            return _target(found)
        return Target(label, "field") if label is not None else None
    if label is None:
        return None
    alike = [one for one in controls if one.label.casefold() == label.casefold()]
    if len(alike) != 1:
        raise Unread(CLICK_FIRST, "no_field")
    return _target(alike[0])


def _checked(token: str, target: Target | None) -> str:
    """The text, if the strict format takes it and the name of its field."""
    action = parse_line(f"type {_spelled(target or Target('any', 'field'))} {token}").action
    if action is None or action.text is None:
        raise BadLine("bad_text")
    return action.text


def _into(text: str, target: Target | None, focus: Focus, untargeted: bool) -> Action:
    """The text for this field, or for the one that was clicked last."""
    if target is None and focus.clicked is not None:
        target = focus.clicked.target
    if target is not None and target.role not in _NO_FIELDS:
        return Action("type", text=text, target=target)
    if untargeted:
        return Action("type", text=text)
    raise Unread(CLICK_FIRST, "no_field")
