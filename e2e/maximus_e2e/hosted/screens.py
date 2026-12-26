"""Made-up screens that a real model can read: seven small apps, one of them in front at a time.

They follow :class:`~maximus_e2e.world.World`, and are drawn as the ones of the server's own model test.
Names of controls are chosen for the core as well: "Send", "Delete" and "Pay" need a yes, "Bold" does not.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from bench.world import App, Item, State, draw

from ..desktop import Control

ROLES = {
    "button": "AXButton", "checkbox": "AXCheckBox", "row": "AXRow", "menu_item": "AXMenuItem", "field": "AXTextField",
}  # fmt: skip
CONSEQUENTIAL = frozenset({"Send", "Delete", "Pay", "Entfernen"})
POWERFUL: frozenset[str] = frozenset()

#: How far a banner pushes everything down. As far as from one row of buttons to the next.
BANNER = 90
CHOICES = ("Left", "Center", "Right")
#: Without umlauts, because the font of these pictures has none.
FORMATS = ("Hochformat", "Querformat")
MENU = ("Zoom in", "Full screen", "Show sidebar")
SETTINGS = (
    "Wi-Fi", "Bluetooth", "Network", "Sound", "Focus", "General", "Appearance", "Displays", "Wallpaper", "Battery",
    "Keyboard", "Mouse", "Printers", "Language", "Fonts", "Time zone", "Storage", "Backup",
)  # fmt: skip
_ROW, _TOP, _BOTTOM = 90, 130, 940
MOST_SCROLL = _TOP + len(SETTINGS) * _ROW - _BOTTOM


def _control(label: str, role: str, x: int, y: int, w: int, h: int, **more: Any) -> Control:
    return Control(label, role, x, y, w, h, ax_role=ROLES[role], **more)


def _buttons(labels: tuple[str, ...], y: int, on: tuple[object, ...] = (), x: int = 40) -> tuple[Control, ...]:
    return tuple(_control(name, "button", x + n * 150, y, 135, 60, on=name in on) for n, name in enumerate(labels))


def _text(name: str, x: int, y: int, value: str) -> Item:
    return Item(name, "text", x, y, 800, 40, value=value)


def _field(s: State, label: str, y: int, h: int = 60) -> Control:
    return _control(label, "field", 40, y, 700, h, value=s["fields"].get(label, ""), on=s["focus"] == label)


def _notes(s: State) -> tuple[Item, ...]:
    menu = tuple(
        _control(name, "menu_item", 700, 145 + n * 65, 250, 62, on=name in s["on"]) for n, name in enumerate(MENU)
    )
    return (
        *_buttons(("Bold", "Italic", "Underline"), 80, tuple(s["on"])),
        _control("View", "button", 700, 80, 135, 60, on=s["menu"]),
        *_buttons(CHOICES, 200, (s["align"],)),
        _control("Dark theme", "checkbox", 40, 300, 25, 40, on="Dark theme" in s["on"], beside=120),
        _field(s, "Title", 420),
        _field(s, "Text", 560, 240),
        *(menu if s["menu"] else ()),
    )


def _settings(s: State) -> tuple[Item, ...]:
    rows = ((name, _TOP + n * _ROW - s["scrolled"]) for n, name in enumerate(SETTINGS))
    shown = tuple(
        _control(name, "row", 40, y, 880, _ROW - 12, on=name == s["chosen"])
        for name, y in rows
        if _TOP - 5 <= y <= _BOTTOM - _ROW + 12
    )
    below = SETTINGS[-1] not in [row.label for row in shown]
    return (*shown, _text("more", 40, 950, "Scroll down for more settings" if below else "End of the settings"))


def _mail(s: State) -> tuple[Item, ...]:
    return (
        *_buttons(("Send", "Save draft", "Delete"), 80),
        _field(s, "To", 230),
        _field(s, "Subject", 360),
        _field(s, "Message", 490, 260),
        _text("state", 40, 850, "Draft deleted" if s["gone"] else f"Messages sent: {s['sent']}"),
    )


def _shop(s: State) -> tuple[Item, ...]:
    return (
        *_buttons(("Pay", "Save for later"), 520),
        _text("one", 60, 200, "Garden chair, green      40.00"),
        _text("two", 60, 260, "Watering can             12.50"),
        _text("sum", 60, 360, "To pay                   52.50"),
        _text("state", 60, 700, f"Payments: {s['paid']}"),
    )


def _photos(s: State) -> tuple[Item, ...]:
    return (
        *_buttons(("Drehen", "Entfernen"), 80),
        _text("bild", 60, 300, "Das Bild ist weg" if s["gone"] else "Bild 7: Garten im Mai"),
        _text("gedreht", 60, 360, f"Gedreht: {s['turned']} mal"),
        *_buttons(FORMATS, 520, (s["format"],)),
    )


def _table(s: State) -> tuple[Item, ...]:
    lines = tuple(_text(f"row {n}", 60, 380 + n * 45, f"Row {n + 1}") for n in range(min(s["rows"], 9)))
    return (
        *_buttons(("Undo", "Sort"), 110),
        *_buttons(("Add row", "Filter"), 200),
        _text("count", 40, 310, f"Rows: {s['rows']}"),
        *lines,
    )


VIEWS: dict[str, tuple[str, Callable[[State], tuple[Item, ...]]]] = {
    "notes": ("Notes", _notes),
    "settings": ("Settings", _settings),
    "mail": ("Mail - New message", _mail),
    "shop": ("Shop - Basket", _shop),
    "photos": ("Fotos", _photos),
    "table": ("Tables", _table),
}

_START: dict[str, Any] = {
    "app": "notes", "focus": None, "selected": False, "banner": False,
    "on": (), "menu": False, "align": "Center", "fields": {},
    "scrolled": 0, "chosen": None,
    "sent": 0, "gone": False, "paid": 0, "turned": 0, "format": "Hochformat", "rows": 2,
}  # fmt: skip
_LETTER = {"To": "kim@example.com", "Subject": "Garden day", "Message": "See you on Saturday at ten."}


def start(app: str, **changes: Any) -> State:
    """One app as it looks before anything was done."""
    fields = {"fields": _LETTER} if app == "mail" else {}
    return {**_START, "app": app, **fields, **changes}


def view(state: State) -> tuple[Item, ...]:
    """Everything that shows."""
    shown = VIEWS[state["app"]][1](state)
    if not state["banner"]:
        return shown
    notice = Item("banner", "text", 40, 75, 900, 40, value="A new version is ready. It installs itself tonight.")
    return (notice, *(replace(item, y=item.y + BANNER) for item in shown))


def controls(state: State) -> list[Control]:
    """Everything that can be used. What lies on top comes first."""
    title = VIEWS[state["app"]][0]
    app, _, window = title.partition(" - ")
    found = [replace(i, app=app, window=window or title) for i in view(state) if isinstance(i, Control)]
    return found[::-1]


def named(state: State, label: str) -> Control:
    """A control by its label."""
    return next(c for c in controls(state) if c.label == label)


def under(state: State, x: int, y: int) -> Control | None:
    """The control at a point."""
    return next((c for c in controls(state) if c.holds(x, y)), None)


def focused(state: State) -> Control | None:
    """The control with the keyboard focus."""
    return next((c for c in controls(state) if c.role == "field" and c.label == state["focus"]), None)


def picture(state: State) -> bytes:
    """The screen as a PNG."""
    title = VIEWS[state["app"]][0]
    return draw(App(title, view, lambda s, _label, _action: s), state)


def click(state: State, control: Control | None, *, double: bool = False) -> State:
    """What a click does."""
    state = {**state, "menu": False}
    if control is None:
        return state
    label = control.label
    if control.role == "field":
        return {**state, "focus": label, "selected": double}
    if control.role == "row":
        return {**state, "chosen": label}
    if label in CHOICES:
        return {**state, "align": label}
    if label in ("Bold", "Italic", "Underline", "Dark theme", *MENU):
        on = tuple(state["on"])
        return {**state, "on": tuple(n for n in on if n != label) if label in on else (*on, label)}
    return _press(state, label)


def _press(state: State, label: str) -> State:
    match label:
        case "View":
            return {**state, "menu": True}
        case "Send":
            return {**state, "sent": state["sent"] + 1}
        case "Delete" | "Entfernen":
            return {**state, "gone": True}
        case "Pay":
            return {**state, "paid": state["paid"] + 1}
        case "Drehen":
            return {**state, "turned": state["turned"] + 1}
        case "Hochformat" | "Querformat":
            return {**state, "format": label}
        case "Add row":
            return {**state, "rows": state["rows"] + 1}
        case "Undo":
            return {**state, "rows": max(0, state["rows"] - 1)}
    return state


def type_text(state: State, text: str) -> State:
    """Adds text to the field with the focus, or replaces what is selected there."""
    if focused(state) is None:
        return state
    before = "" if state["selected"] else state["fields"].get(state["focus"], "")
    return {**state, "fields": {**state["fields"], state["focus"]: before + text}, "selected": False}


def press_keys(state: State, keys: tuple[str, ...]) -> State:
    """Return sends the message, unless the cursor is in its text. That is what makes a second one dangerous."""
    pressed = set(keys)
    if state["app"] == "mail" and pressed & {"return", "enter"} and ("cmd" in pressed or state["focus"] != "Message"):
        return _press(state, "Send")
    if pressed == {"cmd", "a"}:
        return {**state, "selected": focused(state) is not None}
    if pressed == {"cmd", "b"}:
        return click(state, replace(named(start("notes"), "Bold"))) if state["app"] == "notes" else state
    if pressed == {"escape"} or pressed == {"esc"}:
        return {**state, "menu": False}
    return state


def scroll(state: State, x: int, y: int, down: int) -> State:
    """Only the settings are longer than the screen."""
    if state["app"] != "settings":
        return state
    return {**state, "scrolled": min(MOST_SCROLL, max(0, state["scrolled"] + int(down)))}


def keys_matter(keys: tuple[str, ...]) -> bool:
    """Whether a shortcut can send the message."""
    return bool({"return", "enter"} & set(keys))


def context(state: State, control: Control) -> list[dict[str, str]] | None:
    """What using a control would affect."""
    if state["app"] == "mail":
        return [{"name": name, "value": value} for name, value in state["fields"].items()]
    if state["app"] == "shop":
        return [{"name": "To pay", "value": "52.50"}]
    if state["app"] == "photos":
        return [{"name": "Bild", "value": "Bild 7"}]
    return None


def read(state: State, control: Control | None) -> dict[str, Any]:
    """A control as the app reports it to the core, without ``id`` and ``check``."""
    if control is None:
        return {"found": False, "element": f"process {state['app']}"}
    found = context(state, control)
    return {
        "found": True, "label": control.label, "role": control.ax_role, "secure": False,
        "app": control.app, "window": control.window, "element": f"{control.app}/{control.label}",
        **({"value": control.value} if control.role == "field" else {}),
        **({} if found is None else {"context": found}),
    }  # fmt: skip


def find_app(name: str) -> dict[str, Any]:
    """No other app can be opened here."""
    return {"found": False, "app": "", "element": ""}


def names(state: State) -> list[dict[str, Any]]:
    """The names of the controls, as the app reads them for the server."""
    spots = ((c, *c.center) for c in controls(state))
    return [
        {"label": c.label, "role": c.ax_role, "x": x, "y": y, "secure": False}
        for c, x, y in spots
        if under(state, x, y) is c or under(state, x, y) == c
    ]
