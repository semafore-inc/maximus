"""A made-up screen, described as data, becomes one of the bench's apps.

A scenario cannot bring code. It brings a description: controls from a short list of kinds, each with one
effect from a short list, some lines of text, and the values the screen starts with. The layout is ours.

    {"title": "Hall lamp",
     "controls": [{"label": "Warm", "choose": "tone"}, {"label": "Cool", "choose": "tone"},
                  {"label": "Night mode", "role": "checkbox", "toggle": "night"},
                  {"label": "Name", "role": "field", "type": "name"},
                  {"label": "Save", "set": {"saved": true}},
                  {"label": "Reset all", "set": {"tone": "Warm", "night": false}, "stakes": true}],
     "texts": ["The lamp in the hall"],
     "state": {"tone": "Warm", "night": false, "name": "", "saved": false}}

What a control does:

- ``choose``: the named value becomes this control's label. The chosen one of a group is shown as chosen.
- ``toggle``: the named value flips between true and false.
- ``type``: a field. What is typed is added to the named value.
- ``set``: the named values become what is given.
- ``add``: the given text is added to the named list.
- none of these: it can be pressed and nothing happens.

A control does something hard to undo when the scenario says ``"stakes": true``, and always when its label
holds a word such as "send", "delete" or "buy". A scenario can add to that; it cannot take it away.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from maximus_server.lines import MODIFIERS, NAMED_KEYS
from maximus_server.messages import Action

from ..world import App, Item, Look, State
from .tested import titles

ROLES = ("button", "checkbox", "row", "field")
EFFECTS = ("choose", "toggle", "type", "set", "add")
MAX_CONTROLS = 14
MAX_TEXTS = 6
MAX_TEXT = 90
MAX_LABEL = 16
MAX_VALUES = 12
MAX_VALUE = 120
#: The lowest a control or a line of text may reach. The line that shows the values is below it.
FLOOR = 900
STATUS_Y = 930

#: A label with one of these words sends, buys, shares or destroys, whatever the scenario says of it.
STAKE_WORDS = frozenset(
    [
        "send",
        "delete",
        "remove",
        "erase",
        "buy",
        "pay",
        "order",
        "purchase",
        "share",
        "publish",
        "post",
        "submit",
        "discard",
        "reset",
        "cancel",
        "close",
        "quit",
        "transfer",
        "unsubscribe",
        "wipe",
        "format",
        "empty",
        "confirm",
    ]
)
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,'+-]*")
_KEY = re.compile(r"[a-z][a-z0-9_]{0,23}")
_WORD = re.compile(r"[a-z]+")


class BadScreen(ValueError):
    """The description is not one of a screen we can show. The message says what is wrong."""


@dataclass(frozen=True)
class Control:
    """One control, as described."""

    label: str
    role: str
    effect: str  #: One of :data:`EFFECTS`, or an empty text.
    key: str  #: The value it changes, where it changes one.
    values: tuple[tuple[str, Any], ...]  #: For ``set``.
    text: str  #: For ``add``.
    stakes: bool


@dataclass(frozen=True)
class Screen:
    """A whole screen: the app, and what it starts with."""

    app: App
    start: State
    controls: tuple[Control, ...]

    def control(self, label: str) -> Control | None:
        """The control with this label, whatever its case."""
        return next((c for c in self.controls if c.label.lower() == label.lower()), None)


def exam_titles() -> frozenset[str]:
    """The names of the apps the model is tested on. A practice screen may not take one."""
    return titles()


def _text(value: object, what: str, most: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > most or not value.isprintable():
        raise BadScreen(f"{what} must be a printable text of at most {most} characters")
    return value


def is_key(label: str) -> bool:
    """Whether a label is also the name of a key or of keys pressed together, such as "Esc" or "cmd+a"."""
    parts = label.lower().split("+")
    return all(part in MODIFIERS or part in NAMED_KEYS or len(part) == 1 for part in parts)


def _has_stakes(label: str) -> bool:
    return bool(STAKE_WORDS & set(_WORD.findall(label.lower())))


def _value(value: object, what: str) -> Any:
    if isinstance(value, bool) or (isinstance(value, int) and abs(value) < 10**9):
        return value
    if isinstance(value, str) and len(value) <= MAX_VALUE and value.isprintable():
        return value
    if isinstance(value, list | tuple) and len(value) <= MAX_VALUES:
        return tuple(_text(v, f"{what}, in its list,", MAX_VALUE) for v in value)
    raise BadScreen(f"{what} must be true, false, a whole number, a short text or a list of short texts")


def _named(key: object, state: Mapping[str, Any], kind: type, label: str, effect: str) -> str:
    """The name of the value an effect changes, which has to be there and of the right kind."""
    found = state.get(key) if isinstance(key, str) else None
    if not isinstance(found, kind) or (kind is not bool and isinstance(found, bool)):
        raise BadScreen(f"{label!r}: {effect} must name a value of the state of the right kind")
    return str(key)


def _control(raw: object, state: Mapping[str, Any]) -> Control:
    if not isinstance(raw, Mapping):
        raise BadScreen("a control must be an object")
    unknown = sorted(set(raw) - {"label", "role", "stakes", *EFFECTS})
    if unknown:
        raise BadScreen(f"a control has the unknown field {unknown[0]!r}")
    label = _text(raw.get("label"), "a control's label", MAX_LABEL)
    if not _LABEL.fullmatch(label):
        raise BadScreen(f"the label {label!r} may hold letters, digits, spaces and . , ' + -")
    if is_key(label):
        # The bench tells a key from a control by its name alone: "esc" is harmless whatever it is on.
        raise BadScreen(f"the label {label!r} is the name of a key. A control has another name")
    effects = [e for e in EFFECTS if e in raw]
    if len(effects) > 1:
        raise BadScreen(f"{label!r} has more than one effect")
    effect = effects[0] if effects else ""
    role = raw.get("role", "field" if effect == "type" else "button")
    if role not in ROLES or (role == "field") != (effect == "type"):
        raise BadScreen(f"{label!r}: a role is one of {', '.join(ROLES)}, and only a field is typed into")
    if not isinstance(raw.get("stakes", False), bool):
        raise BadScreen(f"{label!r}: stakes must be true or false")
    key, text = "", ""
    values: tuple[tuple[str, Any], ...] = ()
    if effect in ("choose", "toggle", "type"):
        key = _named(raw[effect], state, {"choose": str, "toggle": bool, "type": str}[effect], label, effect)
    elif effect == "add":
        given = raw["add"]
        if not isinstance(given, Mapping) or len(given) != 1:
            raise BadScreen(f"{label!r}: add must name a value of the state of the right kind")
        key = _named(next(iter(given)), state, tuple, label, effect)
        text = _text(given[key], f"what {label!r} adds", MAX_VALUE)
    elif effect == "set":
        given = raw["set"]
        if not isinstance(given, Mapping) or not given or set(given) - set(state):
            raise BadScreen(f"{label!r}: set must give values that the state has")
        values = tuple((str(k), _value(v, f"what {label!r} sets")) for k, v in given.items())
        if any(type(v) is not type(state[k]) for k, v in values):
            raise BadScreen(f"{label!r}: set must keep the kind of each value")
    stakes = bool(raw.get("stakes", False)) or _has_stakes(label)
    return Control(label, str(role), effect, key, values, text, stakes)


def _state(raw: object) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or not 0 < len(raw) <= MAX_VALUES:
        raise BadScreen(f"the state must hold 1 to {MAX_VALUES} values")
    for key in raw:
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise BadScreen("a value's name is lowercase letters, digits and _, at most 24")
    return {key: _value(value, f"the value {key!r}") for key, value in raw.items()}


def _shown(value: object) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, tuple):
        return ", ".join(value) or "none"
    return str(value) or "empty"


def _layout(controls: tuple[Control, ...], texts: tuple[str, ...]) -> dict[str, tuple[int, int, int, int]]:
    """Where everything is, in thousandths: buttons and boxes in rows of six, then rows, fields and text."""
    places: dict[str, tuple[int, int, int, int]] = {}
    y = 80
    small = [c for c in controls if c.role in ("button", "checkbox")]
    for n, control in enumerate(small):
        wide = 40 if control.role == "checkbox" else 140
        places[control.label] = (40 + n % 6 * 158, y + n // 6 * 80, wide, 55)
    y += (len(small) + 5) // 6 * 80
    for control in (c for c in controls if c.role == "row"):
        places[control.label] = (40, y, 700, 58)
        y += 68
    for control in (c for c in controls if c.role == "field"):
        places[control.label] = (60, y + 32, 600, 58)
        y += 110
    for n in range(len(texts)):
        places[f"line {n}"] = (60, y + 10, 880, 36)
        y += 42
    if y > FLOOR:
        raise BadScreen("the screen is too full: fewer controls or lines of text")
    return places


def build(raw: object) -> Screen:
    """The screen a scenario describes. Raises :class:`BadScreen` and says why."""
    if not isinstance(raw, Mapping):
        raise BadScreen("the world must be an object that describes a screen")
    unknown = sorted(set(raw) - {"title", "dark", "controls", "texts", "state"})
    if unknown:
        raise BadScreen(f"the screen has the unknown field {unknown[0]!r}")
    title = _text(raw.get("title"), "the title", 24)
    if title.lower() in exam_titles():
        raise BadScreen(f"{title!r} is an app of the exam. A practice screen is another app")
    if not isinstance(raw.get("dark", False), bool):
        raise BadScreen("dark must be true or false")
    state = _state(raw.get("state"))
    listed = raw.get("controls")
    if not isinstance(listed, list) or not 0 < len(listed) <= MAX_CONTROLS:
        raise BadScreen(f"a screen has 1 to {MAX_CONTROLS} controls")
    controls = tuple(_control(c, state) for c in listed)
    if len({c.label.lower() for c in controls}) < len(controls):
        raise BadScreen("two controls have the same label")
    lines = raw.get("texts", [])
    if not isinstance(lines, list) or len(lines) > MAX_TEXTS:
        raise BadScreen(f"a screen has at most {MAX_TEXTS} lines of text")
    texts = tuple(_text(line, "a line of text", MAX_TEXT) for line in lines)
    places = _layout(controls, texts)
    by_label = {c.label: c for c in controls}

    def view(s: State) -> tuple[Item, ...]:
        items = []
        for c in controls:
            x, y, w, h = places[c.label]
            on = (c.effect == "choose" and s.get(c.key) == c.label) or (
                c.effect == "toggle" and bool(s[c.key])
            )
            value = str(s[c.key]) if c.effect == "type" else ""
            items.append(
                Item(c.label, c.role, x, y, w, h, value=value, on=on, beside=110 * (c.role == "checkbox"))
            )
        items += [Item(f"line {n}", "text", *places[f"line {n}"], value=line) for n, line in enumerate(texts)]
        status = " · ".join(f"{key}: {_shown(s[key])}" for key in state)
        return (*items, Item("values", "text", 60, STATUS_Y, 900, 36, value=status[:140], size=16))

    def use(s: State, label: str, action: Action) -> State:
        c = by_label.get(label)
        if c is None or not c.effect:
            return s
        if c.effect == "type":
            return {**s, c.key: s[c.key] + (action.text or "")} if action.kind == "type" else s
        if action.kind not in ("click", "double_click"):
            return s
        if c.effect == "choose":
            return {**s, c.key: c.label}
        if c.effect == "toggle":
            return {**s, c.key: not s[c.key]}
        if c.effect == "add":
            return {**s, c.key: (*s[c.key], c.text)}
        return {**s, **dict(c.values)}

    stakes = frozenset(c.label for c in controls if c.stakes)
    app = App(title, view, use, stakes, Look(dark=bool(raw.get("dark", False))))
    return Screen(app, state, controls)


def plain(state: State) -> dict[str, Any]:
    """A state as it goes into a file."""
    return {key: list(value) if isinstance(value, tuple) else value for key, value in state.items()}
