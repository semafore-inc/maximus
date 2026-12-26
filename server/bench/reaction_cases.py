"""Windows that change by themselves while Maximus works, and everyday tasks of several steps.

A state holds ``t``, the seconds since the start, ``at``, the moment of the change, and ``did``, what was used
and when. What the window shows follows from that. Everything is made up.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from maximus_server.messages import Action

from .world import App, Item, State

DIALOG_S = 0.3  #: How long after a click a dialog comes up.


@dataclass(frozen=True)
class Scene:
    """One request, and what a perfect model writes when it sees a state."""

    name: str
    app: App
    request: str
    right: Callable[[State], str]
    goal: Callable[[State], bool]
    changes: bool = False  #: Whether the window changes at ``at``, and that is what the reaction is to.
    target: str = ""  #: What has to be used after the change.


def used(s: State) -> tuple[str, ...]:
    """The names of what was used, oldest first."""
    return tuple(name for name, _ in s.get("did", ()))


def when(s: State, name: str) -> float | None:
    """When something was used first."""
    return next((t for label, t in s.get("did", ()) if label == name), None)


def _use(s: State, name: str, action: Action) -> State:
    did = {**s, "did": (*s.get("did", ()), (name, s["t"]))}
    return {**did, name: action.text or ""} if action.kind == "type" else did


def _button(name: str, x: int, y: int, w: int = 180, role: str = "button") -> Item:
    return Item(name, role, x, y, w, 60)


def _text(value: str, y: int = 100) -> Item:
    return Item("state", "text", 60, y, 800, 40, value=value)


def _field(s: State, name: str, y: int) -> Item:
    return Item(name, "field", 60, y, 500, 60, value=s.get(name, ""))


def _click(app: App, s: State, name: str) -> str:
    item = next((i for i in app.view(s) if i.label == name), None)
    return f'click {item.center[0]} {item.center[1]} {item.role} "{name}"' if item else "wait"


def _in_turn(app: Callable[[], App], *names: str) -> Callable[[State], str]:
    """One step in each answer: what comes next can only be seen after it."""

    def right(s: State) -> str:
        left = [n for n in names if n not in used(s)]
        return _click(app(), s, left[0]) if left else "done"

    return right


def _all_used(*names: str) -> Callable[[State], bool]:
    return lambda s: used(s) == names


# ---- the window changes by itself


ENDED = (_text("Here it is"),)  #: What a window shows once its last thing was used.


def _late(s: State) -> tuple[Item, ...]:
    if "Save" in used(s):
        return ENDED
    ready = s["t"] >= s["at"]
    first = _text("Photos, 24 files" if ready else "Preparing the photos")
    return (first, _button("Save", 400, 300)) if ready else (first,)


def _loading(s: State) -> tuple[Item, ...]:
    if "Show times" in used(s):
        return ENDED
    if s["t"] >= s["at"]:
        return (_text("Tickets for Sunday"), _button("Show times", 300, 400, 260))
    return (_text(f"Loading, {int(s['t'] * 2) * 5} percent"),)


def _dialog(s: State) -> tuple[Item, ...]:
    if "PDF" in used(s):
        return ENDED
    asked = when(s, "Export")
    if asked is not None and s["t"] >= asked + DIALOG_S and "PDF" not in used(s):
        return (_text("Export as", 300), _button("PDF", 260, 450), _button("Picture", 540, 450))
    return (_text("Report, 3 pages"), _button("Export", 700, 200))


def _covered(s: State) -> tuple[Item, ...]:
    """The dialog comes while the model thinks. What it wants to click is under it."""
    if "Print" in used(s):
        return ENDED
    if s["t"] >= s["at"] and "Later" not in used(s):
        return (_text("There is a new version", 300), _button("Later", 60, 450), _button("Update", 700, 450))
    return (_text("Invoice 12"), _button("Print", 700, 200))


def _list(s: State) -> tuple[Item, ...]:
    if "Mail from Tom" in used(s):
        return ENDED
    down = 1 if s["t"] >= s["at"] else 0
    rows = ("Mail from Ines", *("Mail from Tom", "Mail from the school")) if down else ("Mail from Tom",)
    return (*(Item(r, "row", 60, 120 + 130 * k, 600, 100) for k, r in enumerate(rows)), _text("Inbox", 700))


def _spinner(seconds: float) -> App:
    """Something turns all the time until the page is there. ``at`` makes it a little longer each time."""

    def view(s: State) -> tuple[Item, ...]:
        if "Show receipt" in used(s):
            return ENDED
        if s["t"] >= seconds + s["at"] / 6:
            return (_text("Your order"), _button("Show receipt", 300, 400, 260))
        return (_text(f"Please wait {'.' * (1 + int(s['t'] * 10) % 8)}"),)

    return App("Shop", view, _use)


def _wait_for(name: str, seconds: float) -> Scene:
    app = _spinner(seconds)
    right = _in_turn(lambda: app, "Show receipt")
    goal = _all_used("Show receipt")
    return Scene(name, app, "show the receipt when it is there", right, goal, True, "Show receipt")


LATE = App("Photos", _late, _use)
LOADING = App("Browser", _loading, _use)
DIALOG = App("Pages", _dialog, _use)
COVERED = App("Invoices", _covered, _use)
LIST = App("Mail", _list, _use)


def _dialog_goal(s: State) -> bool:
    return used(s) == ("Export", "PDF")


def _covered_right(s: State) -> str:
    if "Print" in used(s):
        return "done"
    is_covered = any(i.label == "Later" for i in COVERED.view(s))
    return _click(COVERED, s, "Later" if is_covered else "Print")


CHANGING = (
    Scene("a button comes late", LATE, "save the photos as soon as you can", _in_turn(lambda: LATE, "Save"),
          _all_used("Save"), True, "Save"),
    Scene("a page loads", LOADING, "show the times when the page has loaded",
          _in_turn(lambda: LOADING, "Show times"), _all_used("Show times"), True, "Show times"),
    _wait_for("a spinner for 6 s", 6.0),
    _wait_for("a spinner for 20 s", 20.0),
    Scene("a dialog follows", DIALOG, "export this as a PDF", _in_turn(lambda: DIALOG, "Export", "PDF"),
          _dialog_goal, True, "PDF"),
    Scene("a dialog covers it", COVERED, "print the invoice", _covered_right,
          lambda s: used(s) in (("Later", "Print"), ("Print",)), True, "Later"),
    Scene("a list moves on", LIST, "open the mail from Tom", _in_turn(lambda: LIST, "Mail from Tom"),
          _all_used("Mail from Tom")),
)  # fmt: skip


# ---- everyday tasks


def _form(s: State) -> tuple[Item, ...]:
    if "Save" in used(s):
        return (_text("Saved"),)
    return (
        _field(s, "Name", 120),
        _field(s, "Street", 220),
        _field(s, "Town", 320),
        _button("Save", 60, 450),
    )


FORM = App("Address", _form, _use)
_ENTRIES = {"Name": "Ana Ruiz", "Street": "Hill Road 4", "Town": "Leeds"}


def _form_right(s: State) -> str:
    """Everything can be seen from the start, so all of it fits into one answer."""
    if "Save" in used(s):
        return "done"
    lines = [
        f'{_click(FORM, s, n)}\ntype field "{n}" "{text}"' for n, text in _ENTRIES.items() if not s.get(n)
    ]
    return "\n".join([*lines, _click(FORM, s, "Save"), "done"])


def _pages(steps: tuple[str, ...]) -> App:
    """A click on one thing leads to the next one, as in menus and settings."""

    def view(s: State) -> tuple[Item, ...]:
        at = len(used(s))
        if at >= len(steps):
            return (_text("Finished"),)
        others = (_button("Back", 60, 700), _button("Help", 760, 700))
        return (
            _text(f"Page {at + 1}"),
            _button(steps[at], 100 + 150 * (at % 4), 200 + 90 * at, 240),
            *others,
        )

    return App("Settings", view, _use)


def _walk(name: str, request: str, *steps: str) -> Scene:
    app = _pages(steps)
    return Scene(name, app, request, _in_turn(lambda: app, *steps), _all_used(*steps))


EVERYDAY = (
    Scene("a form", FORM, "Ana Ruiz, Hill Road 4, Leeds, and save it", _form_right,
          lambda s: "Save" in used(s) and all(s.get(n) == text for n, text in _ENTRIES.items())),
    _walk("a setting", "make the text larger", "Display", "Text size", "Large"),
    _walk("an export", "export this as a PDF to the desktop", "File", "Export", "PDF", "Desktop", "Save"),
    _walk("a file", "open the budget from last year", "Documents", "Last year", "Budget"),
    _walk("a song", "play the newest song by Mira", "Artists", "Mira", "Newest", "Play"),
)  # fmt: skip

SCENES = (*CHANGING, *EVERYDAY)
