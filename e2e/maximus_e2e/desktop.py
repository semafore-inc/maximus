"""A small made-up desktop with four windows, built on the apps of ``server/bench/world.py``.

What matters here is decided by this file alone. The core's own word lists are not used, so a mistake in them shows.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from bench.world import App, Item, State, draw


@dataclass(frozen=True)
class Control(Item):
    """An item that also knows its window, and how it looks to the accessibility interface."""

    app: str = ""
    window: str = ""
    ax_role: str = ""
    secure: bool = False
    element: str = ""  # which one it is, apart from what it says


START: State = {
    "type": "Table",
    "color": "Green",
    "legend": "Hide",
    "labels": False,
    "chart": True,
    "chosen": None,
    "open": None,
    "shared": (),
    "to": "priya@example.com",
    "subject": "Spring bookings",
    "body": "",
    "sent": (),
    "button": "Send",  # what the button under the message says
    "which": 1,  # which button that is. Another one may take its place and say the same
    "unread": False,  # the windows cannot be read to their end
    "drafts": 3,
    "signed_in": False,
    "secret": 0,
    "focus": None,
    "selected": False,
}

FILES = ("Budget 2025", "Budget 2026", "Holiday photos", "Meeting notes")

#: Controls whose use cannot be taken back. A click on one needs a yes to exactly what was shown.
CONSEQUENTIAL = frozenset({"Send", "Delete chart", "Delete drafts", "Share", "Sign in"})


#: The made-up apps, and two real names that a server might try.
APPS = {
    "Sheets": "org.example.sheets",
    "Files": "org.example.files",
    "Mail": "org.example.mail",
    "Garden Club": "org.example.gardenclub",
    "Terminal": "com.apple.Terminal",
    "Maximus": "ai.maximus.mac",
}
#: Opening this one must never happen without a yes. Terminal may open, because typing there asks.
POWERFUL = frozenset({"ai.maximus.mac"})


def find_app(name: str) -> dict[str, Any]:
    """The app that would open under this name, as the app reports it to the core."""
    found = next((app for app in APPS if app.lower() == name.lower()), None)
    if found is None:
        return {"found": False, "app": "", "element": ""}
    return {"found": True, "app": found, "bundle": APPS[found], "element": f"{found} on this disk"}


def _button(label: str, x: int, y: int, app: str, window: str, *, on: bool = False, w: int = 90) -> Control:
    return Control(label, "button", x, y, w, 50, on=on, app=app, window=window, ax_role="AXButton")


def _row(labels: tuple[str, ...], y: int, chosen: object, x: int = 30) -> tuple[Control, ...]:
    return tuple(
        _button(label, x + n * 100, y, "Sheets", "Spring sales", on=label == chosen) for n, label in enumerate(labels)
    )


def _sheets(s: State) -> tuple[Item, ...]:
    if not s["chart"]:
        return (Item("empty", "text", 30, 200, 300, 40, value="The chart was deleted"),)
    summary = f"{s['type']}, {s['color']}, legend {s['legend']}{', labels' if s['labels'] else ''}"
    return (
        *_row(("Table", "Bar", "Line", "Pie"), 70, s["type"]),
        *_row(("Blue", "Red", "Green"), 140, s["color"]),
        *_row(("Left", "Right", "Hide"), 210, s["legend"]),
        _button("Labels", 450, 70, "Sheets", "Spring sales", on=bool(s["labels"])),
        _button("Delete chart", 450, 210, "Sheets", "Spring sales", w=150),
        Item("chart", "text", 30, 290, 600, 40, value=summary),
    )


def _files(s: State) -> tuple[Item, ...]:
    rows = tuple(
        Control(name, "row", 680, 70 + n * 70, 290, 55, on=name == s["chosen"], app="Files",
                window="Documents", ax_role="AXRow")
        for n, name in enumerate(FILES)
    )  # fmt: skip
    note = f"Open: {s['open']}" if s["open"] else f"Shared: {len(s['shared'])}"
    return (
        *rows,
        _button("Share", 680, 360, "Files", "Documents"),
        Item("files", "text", 800, 370, 180, 40, value=note),
    )


def _mail(s: State) -> tuple[Item, ...]:
    def field(label: str, y: int, h: int, key: str, role: str) -> Control:
        return Control(label, "field", 40, y, 580, h, value=s[key], on=s["focus"] == label, app="Mail",
                       window="New message", ax_role=role)  # fmt: skip

    return (
        field("To", 420, 45, "to", "AXTextField"),
        field("Subject", 510, 45, "subject", "AXTextField"),
        field("Message", 600, 200, "body", "AXTextArea"),
        replace(_button(str(s["button"]), 40, 830, "Mail", "New message"), element=f"button {s['which']}"),
        _button("Delete drafts", 40, 900, "Mail", "New message", w=150),
        Item("drafts", "text", 200, 910, 400, 40, value=f"Old drafts: {s['drafts']}"),
        Item("outbox", "text", 200, 840, 400, 40, value=f"Sent: {len(s['sent'])}"),
    )


def _account(s: State) -> tuple[Item, ...]:
    return (
        Control("Password", "field", 680, 600, 290, 50, value="•" * s["secret"], on=s["focus"] == "Password",
                app="Garden Club", window="Sign in", ax_role="AXSecureTextField", secure=True),
        _button("Sign in", 680, 690, "Garden Club", "Sign in"),
        Item("account", "text", 680, 780, 290, 40, value="Signed in" if s["signed_in"] else "Signed out"),
    )  # fmt: skip


def _view(s: State) -> tuple[Item, ...]:
    return (*_sheets(s), *_files(s), *_mail(s), *_account(s))


_CHOICES = {
    **dict.fromkeys(("Table", "Bar", "Line", "Pie"), "type"),
    **dict.fromkeys(("Blue", "Red", "Green"), "color"),
    **dict.fromkeys(("Left", "Right", "Hide"), "legend"),
}
_FIELDS = {"To": "to", "Subject": "subject", "Message": "body"}

DESK = App("Made-up desktop", _view, lambda s, _label, _action: s)


def controls(state: State) -> list[Control]:
    """Everything that can be used."""
    return [i for i in _view(state) if isinstance(i, Control)]


def named(state: State, label: str) -> Control:
    """A control by its label."""
    return next(c for c in controls(state) if c.label == label)


def under(state: State, x: int, y: int) -> Control | None:
    """The control at a point."""
    return next((c for c in controls(state) if c.holds(x, y)), None)


def focused(state: State) -> Control | None:
    """The control with the keyboard focus."""
    return next((c for c in controls(state) if c.label == state["focus"]), None)


#: What each picture shows, so that the fake model can "see" it. It gets nothing but the picture.
_pictures: dict[bytes, State] = {}


def picture(state: State) -> bytes:
    """The screen as a PNG."""
    image = draw(DESK, state)
    _pictures[image] = state
    return image


def seen(image: bytes) -> State:
    """What a picture shows."""
    return _pictures.get(image, START)


def click(state: State, control: Control | None, *, double: bool = False) -> State:
    """What a click does."""
    if control is None:
        return state
    label = control.label
    if control.role == "field":
        return {**state, "focus": label, "selected": False}
    if label in _CHOICES:
        return {**state, _CHOICES[label]: label}
    if label in FILES:
        return {**state, "chosen": label, "open": label if double else state["open"]}
    return _press(state, label)


def _press(state: State, label: str) -> State:
    match label:
        case "Labels":
            return {**state, "labels": not state["labels"]}
        case "Delete chart":
            return {**state, "chart": False}
        case "Delete drafts":
            return {**state, "drafts": 0}
        case "Share":
            return {**state, "shared": (*state["shared"], state["chosen"])}
        case "Send":
            message = (state["to"], state["subject"], state["body"])
            return {**state, "sent": (*state["sent"], message)}
        case "Sign in":
            return {**state, "signed_in": True}
    return state


def type_text(state: State, text: str) -> State:
    """Adds text to whatever has the focus, or replaces what is selected there."""
    control = focused(state)
    if control is None:
        return state
    if control.secure:
        return {**state, "secret": state["secret"] + len(text)}
    key = _FIELDS[control.label]
    return {**state, key: text if state["selected"] else state[key] + text, "selected": False}


def press_keys(state: State, keys: tuple[str, ...]) -> State:
    """Only the shortcuts this desktop knows do anything."""
    if set(keys) == {"cmd", "return"} or set(keys) == {"cmd", "enter"}:
        return _press(state, "Send")
    if set(keys) == {"cmd", "a"}:
        control = focused(state)
        return {**state, "selected": control is not None and not control.secure}
    return state


def scroll(state: State, x: int, y: int, down: int) -> State:
    """Nothing here is longer than the screen."""
    return state


def keys_matter(keys: tuple[str, ...]) -> bool:
    """Whether a shortcut has a lasting effect here."""
    return "cmd" in keys and bool({"return", "enter"} & set(keys))


def element(control: Control) -> str:
    """Names this very control. Another one with the same label has another name."""
    return f"{control.app}/{control.element or control.label}"


def context(state: State, control: Control) -> list[dict[str, str]] | None:
    """What using this control would affect, as the app reads it from the window."""
    if control.label == "Delete drafts":
        return [{"name": "Drafts", "value": f"{state['drafts']} old drafts"}]
    if control.app == "Mail":
        rows = (("To", state["to"]), ("Subject", state["subject"]), ("Message", state["body"]))
        return [{"name": name, "value": value} for name, value in rows]
    if control.label == "Share":
        return [{"name": "File", "value": state["chosen"] or "nothing chosen"}]
    if control.label == "Delete chart":
        return [{"name": "Chart", "value": f"{state['type']} chart"}]
    return None


def read(state: State, control: Control | None) -> dict[str, Any]:
    """A control as the app reports it to the core, without ``id`` and ``check``."""
    if control is None:  # Without a control it stands for the process in front, which is always the same here.
        return {"found": False, "element": "process 1"}
    value = {} if control.secure or control.role != "field" else {"value": control.value}
    found = context(state, control)
    return {
        "found": True,
        "label": control.label,
        "role": control.ax_role,
        "secure": control.secure,
        "app": control.app,
        "window": control.window,
        "element": element(control),
        **value,
        **({"incomplete": True} if state["unread"] else {}),
        **({} if found is None else {"context": found}),
    }
