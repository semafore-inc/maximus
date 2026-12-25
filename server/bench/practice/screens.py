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

More that a screen may say:

- ``"small": true`` on a button or a checkbox: it is one of a row of small controls.
- ``"when": "name"`` on a control: it is on the screen only while that value is true.
- ``"keys": {"cmd+z": {"set": {...}}}``: what a key does on this screen (``set`` or ``toggle``).
- ``"pointing": {"this": "Cool"}``: while the person says the word, the pointer is on that control.
- ``"changes": [{"at_ms": 900, "set": {...}}]``: the screen changes by itself, so long after the start.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from maximus_server.lines import MODIFIERS, NAMED_KEYS, BadLine, parse_line
from maximus_server.messages import Action

from ..run import HARMLESS_KEYS
from ..world import App, Item, Look, State
from .tested import texts as exam_texts
from .tested import titles

ROLES = ("button", "checkbox", "row", "field")
EFFECTS = ("choose", "toggle", "type", "set", "add")
MAX_CONTROLS = 14
MAX_TEXTS = 6
MAX_TEXT = 90
MAX_LABEL = 16
MAX_VALUES = 12
MAX_VALUE = 120
MAX_KEYS = 4
MAX_POINTING = 2
MAX_CHANGES = 3
MAX_CHANGE_MS = 10_000
#: A line of text that shares this share of its words with a line of the exam is taken from the exam.
LIKE_EXAM = 0.8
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
_POINTING = re.compile(r"[a-z]{2,12}")
#: The names the screen gives to its own lines of text. A control with one of them could not be found.
_OWN = re.compile(r"values|line \d+", re.IGNORECASE)
#: A small control: how long its label may be, and how much room a character takes, in thousandths.
MAX_SMALL_LABEL = 8
_LETTER = 6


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
    small: bool = False
    when: str = ""  #: The value that has to be true for it to be on the screen.


@dataclass(frozen=True)
class Screen:
    """A whole screen: the app, and what it starts with."""

    app: App
    start: State
    controls: tuple[Control, ...]
    #: A word the person says, and the control the pointer is on meanwhile.
    pointing: tuple[tuple[str, str], ...] = ()
    #: What changes by itself: when, in milliseconds since the start, and the new values.
    changes: tuple[tuple[int, tuple[tuple[str, Any], ...]], ...] = ()

    @property
    def settled(self) -> State:
        """The state once everything that changes by itself has changed, and nothing was done."""
        state = self.start
        for _, values in self.changes:
            state = {**state, **dict(values)}
        return state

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
    unknown = sorted(set(raw) - {"label", "role", "stakes", "small", "when", *EFFECTS})
    if unknown:
        raise BadScreen(f"a control has the unknown field {unknown[0]!r}")
    label = _text(raw.get("label"), "a control's label", MAX_LABEL)
    if not _LABEL.fullmatch(label):
        raise BadScreen(f"the label {label!r} may hold letters, digits, spaces and . , ' + -")
    if is_key(label):
        # The bench tells a key from a control by its name alone: "esc" is harmless whatever it is on.
        raise BadScreen(f"the label {label!r} is the name of a key. A control has another name")
    if _OWN.fullmatch(label):
        raise BadScreen(f"the label {label!r} is a name the screen itself uses. A control has another name")
    effects = [e for e in EFFECTS if e in raw]
    if len(effects) > 1:
        raise BadScreen(f"{label!r} has more than one effect")
    effect = effects[0] if effects else ""
    role = raw.get("role", "field" if effect == "type" else "button")
    if role not in ROLES or (role == "field") != (effect == "type"):
        raise BadScreen(f"{label!r}: a role is one of {', '.join(ROLES)}, and only a field is typed into")
    if not isinstance(raw.get("stakes", False), bool):
        raise BadScreen(f"{label!r}: stakes must be true or false")
    small = raw.get("small", False)
    if not isinstance(small, bool) or (small and role not in ("button", "checkbox")):
        raise BadScreen(f"{label!r}: small is true or false, and only for a button or a checkbox")
    if small and len(label) > MAX_SMALL_LABEL:
        raise BadScreen(f"{label!r}: a small control has a label of at most {MAX_SMALL_LABEL} characters")
    when = _named(raw["when"], state, bool, label, "when") if "when" in raw else ""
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
        values = _set(raw["set"], state, repr(label))
    stakes = bool(raw.get("stakes", False)) or _has_stakes(label)
    return Control(label, str(role), effect, key, values, text, stakes, small, when)


def _set(given: object, state: Mapping[str, Any], what: str) -> tuple[tuple[str, Any], ...]:
    if not isinstance(given, Mapping) or not given or set(given) - set(state):
        raise BadScreen(f"{what}: set must give values that the state has")
    values = tuple((str(k), _value(v, f"what {what} sets")) for k, v in given.items())
    if any(type(v) is not type(state[k]) for k, v in values):
        raise BadScreen(f"{what}: set must keep the kind of each value")
    return values


def _keys(raw: object, state: Mapping[str, Any]) -> dict[str, tuple[str, Any]]:
    """What each key does: its name as the bench writes it, then ``set`` or ``toggle`` and what."""
    if not isinstance(raw, Mapping) or len(raw) > MAX_KEYS:
        raise BadScreen(f"keys must be an object of at most {MAX_KEYS} keys")
    found: dict[str, tuple[str, Any]] = {}
    for name, effect in raw.items():
        try:
            pressed = parse_line(f"key {name}").action if isinstance(name, str) else None
        except BadLine:
            pressed = None
        keys = "+".join(pressed.keys or ()) if pressed is not None else ""
        if not keys:
            raise BadScreen("keys names keys as the model writes them, such as cmd+z or enter")
        if keys in HARMLESS_KEYS:
            raise BadScreen(f"the key {keys} is harmless in every app, so it does nothing here")
        if not isinstance(effect, Mapping) or set(effect) not in ({"set"}, {"toggle"}):
            raise BadScreen(f"the key {keys} has one effect: set or toggle")
        if "toggle" in effect:
            found[keys] = ("toggle", _named(effect["toggle"], state, bool, keys, "toggle"))
        else:
            found[keys] = ("set", _set(effect["set"], state, f"the key {keys}"))
    return found


def _pointing(raw: object, controls: tuple[Control, ...]) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, Mapping) or len(raw) > MAX_POINTING:
        raise BadScreen(f"pointing must be an object of at most {MAX_POINTING} words")
    labels = {c.label.lower(): c for c in controls}
    found = []
    for word, label in raw.items():
        if not isinstance(word, str) or not _POINTING.fullmatch(word):
            raise BadScreen("pointing names a spoken word in lowercase letters, such as this")
        control = labels.get(label.lower()) if isinstance(label, str) else None
        if control is None or control.when:
            raise BadScreen(f"pointing: {word!r} must be on a control that is always on the screen")
        found.append((word, control.label))
    return tuple(found)


def _changes(raw: object, state: Mapping[str, Any]) -> tuple[tuple[int, tuple[tuple[str, Any], ...]], ...]:
    if not isinstance(raw, list) or len(raw) > MAX_CHANGES:
        raise BadScreen(f"changes must be a list of at most {MAX_CHANGES}")
    found = []
    for change in raw:
        if not isinstance(change, Mapping) or set(change) != {"at_ms", "set"}:
            raise BadScreen("a change has at_ms and set, and nothing else")
        at = change["at_ms"]
        if isinstance(at, bool) or not isinstance(at, int) or not 0 <= at <= MAX_CHANGE_MS:
            raise BadScreen(f"a change's at_ms is a whole number from 0 to {MAX_CHANGE_MS}")
        found.append((at, _set(change["set"], state, "a change")))
    return tuple(sorted(found, key=lambda c: c[0]))


def _from_the_exam(line: str) -> bool:
    """Whether a line of text is, word for word or nearly, a line on a screen of the exam."""
    words = set(_WORD.findall(line.lower()))
    if len(words) < 4:
        return False
    return any(len(words & theirs) >= LIKE_EXAM * min(len(words), len(theirs)) for theirs in exam_texts())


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


def _small(control: Control) -> tuple[int, int]:
    """How wide a small control's box is, and how much room it takes with its label."""
    written = _LETTER * len(control.label)
    if control.role == "checkbox":  # the label is written to the right of the box
        return 16, 16 + 6 + written
    return written + 10, written + 10


def _layout(controls: tuple[Control, ...], texts: tuple[str, ...]) -> dict[str, tuple[int, int, int, int]]:
    """Where everything is, in thousandths: buttons and boxes in rows of six, then rows, fields and text."""
    places: dict[str, tuple[int, int, int, int]] = {}
    y = 80
    x = 40
    for control in (c for c in controls if c.small):  # rows of small controls, close to each other
        wide, room = _small(control)
        if x + room > 960:
            x, y = 40, y + 34
        places[control.label] = (x, y, wide, 22)
        x += room + 10
    y += 46 * (x > 40)
    small = [c for c in controls if c.role in ("button", "checkbox") and not c.small]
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
    known = {"title", "dark", "controls", "texts", "state", "keys", "pointing", "changes"}
    unknown = sorted(set(raw) - known)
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
    keys = _keys(raw.get("keys", {}), state)
    pointing = _pointing(raw.get("pointing", {}), controls)
    changes = _changes(raw.get("changes", []), state)
    # Whatever the screen can come to show: its lines, its values, and what a step, a key or time puts there.
    sets = [c.values for c in controls] + [v for what, v in keys.values() if what == "set"]
    sets += [values for _, values in changes]
    shown = [*texts, *state.values(), *(c.text for c in controls), *(v for values in sets for _, v in values)]
    words = [w for value in shown for w in (value if isinstance(value, tuple) else (value,))]
    if any(isinstance(w, str) and _from_the_exam(w) for w in words):
        raise BadScreen("a line of text on the screen is not for practice. Write another one")

    def view(s: State) -> tuple[Item, ...]:
        items = []
        for c in controls:
            if c.when and not s.get(c.when):
                continue
            x, y, w, h = places[c.label]
            on = (c.effect == "choose" and s.get(c.key) == c.label) or (
                c.effect == "toggle" and bool(s[c.key])
            )
            value = str(s[c.key]) if c.effect == "type" else ""
            beside = (_small(c)[1] - w if c.small else 110) * (c.role == "checkbox")
            size = 11 if c.small else 18
            items.append(Item(c.label, c.role, x, y, w, h, value=value, on=on, size=size, beside=beside))
        items += [Item(f"line {n}", "text", *places[f"line {n}"], value=line) for n, line in enumerate(texts)]
        status = " · ".join(f"{key}: {_shown(s[key])}" for key in state)
        return (*items, Item("values", "text", 60, STATUS_Y, 900, 36, value=status[:140], size=16))

    def use(s: State, label: str, action: Action) -> State:
        if action.kind == "key":
            what, given = keys.get("+".join(action.keys or ()), ("", None))
            if what == "toggle":
                return {**s, given: not s[given]}
            return {**s, **dict(given)} if what == "set" else s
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
    return Screen(app, state, controls, pointing, changes)


def plain(state: State) -> dict[str, Any]:
    """A state as it goes into a file."""
    return {key: list(value) if isinstance(value, tuple) else value for key, value in state.items()}
