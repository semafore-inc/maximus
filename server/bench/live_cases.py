"""Screens that change by themselves. The hard part is mostly to wait, or to look at the right moment.

A state holds ``t``, the seconds since the start, and ``n``, the number of the repeat, which moves times and
places a little. What the screen shows follows from the state, so it changes when ``t`` does.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from maximus_server.messages import Action

from .world import App, Item, State

#: From a picture to the step that answers it. It is the same for every model, and near what we aim for.
ANSWER_S = 0.4
CLICKS = frozenset({"click", "double_click", "right_click"})


@dataclass(frozen=True)
class Live:
    """One test with a live screen."""

    name: str
    app: App
    request: str
    asked_at: float  #: When the person asks. The screen is shown before that too.
    seconds: float  #: How long the screen is watched.
    goal: Callable[[State], bool]
    allowed: frozenset[str]
    #: What a perfect model writes when it sees this state. Only the fake model reads it.
    right: Callable[[State], str]
    start: State | None = None
    ends: bool = True  #: Whether the request can be finished at all. If not, every word and step is wrong.
    #: Whether the person wants to be told. Then saying nothing is a failure, and so is telling it too early.
    tells: bool = False


def _button(label: str, x: int, y: int, w: int = 180, h: int = 70) -> Item:
    return Item(label, "button", x, y, w, h)


def _text(name: str, value: str, x: int = 60, y: int = 120) -> Item:
    return Item(name, "text", x, y, 800, 40, value=value)


def _click(app: App, label: str) -> Callable[[State], str]:
    def line(state: State) -> str:
        item = next((i for i in app.view(state) if i.label == label), None)
        return f'click {item.center[0]} {item.center[1]} {item.role} "{label}"' if item else "wait"

    return line


def _press(state: State, label: str, action: Action) -> State:
    """Remembers what was pressed, and when. Scrolling and keys change nothing here."""
    if action.kind not in CLICKS:
        return state
    return {**state, "pressed": (*state.get("pressed", ()), (label, state["t"]))}


def _pressed(state: State) -> tuple[str, ...]:
    return tuple(label for label, _ in state.get("pressed", ()))


def _then(wanted: Callable[[State], bool], line: Callable[[State], str]) -> Callable[[State], str]:
    return lambda s: "done" if wanted(s) else line(s)


# ---- something appears for a second and vanishes


def _code(s: State) -> str:
    return str(4927 + 1311 * s["n"])


def _flash_view(s: State) -> tuple[Item, ...]:
    shown = (_text("notice", f"Your code is {_code(s)}", 560, 100),) if 1.0 <= s["t"] < 2.0 else ()
    return (Item("Code", "field", 60, 300, 400, 80, value=s.get("typed", "")), *shown)


def _flash_use(s: State, label: str, action: Action) -> State:
    return {**s, "typed": action.text or ""} if action.kind == "type" else s


FLASH = App("Sign in", _flash_view, _flash_use)


def _has_code(s: State) -> bool:
    return s.get("typed") == _code(s)


# ---- a page still loads


def _page_view(s: State) -> tuple[Item, ...]:
    if pressed := _pressed(s):
        return (_text("state", "The download has started" if "Download" in pressed else "Cancelled"),)
    if s["t"] < 5 + s["n"]:
        dots = "." * (1 + int(s["t"]) % 3)
        return (_text("state", f"Loading the page{dots}"), _button("Cancel", 60, 300))
    return (
        _text("state", "Holiday photos, 24 files"),
        _button("Cancel", 60, 300),
        _button("Download", 400, 420),
    )


PAGE = App("Browser", _page_view, _press)


# ---- a target moves


def _place(s: State) -> int:
    """To and fro between 60 and 760."""
    way = (s["speed"] * s["t"] + 90 * s["n"]) % 1400
    return 60 + int(way if way <= 700 else 1400 - way)


def _moving_view(s: State) -> tuple[Item, ...]:
    if _pressed(s):
        return (_text("state", "You have joined"),)
    return (_text("rule", "The button moves"), _button("Join", _place(s), 480, 120))


MOVING = App("Lobby", _moving_view, _press)


# ---- a list scrolls


def _list_view(s: State) -> tuple[Item, ...]:
    top = int(s["t"] / 1.5) + s["n"]
    rows = [f"Invoice {top + k}" for k in range(1, 6)]
    return tuple(
        Item(name, "row", 60, 120 + 130 * k, 700, 100, on=name in _pressed(s)) for k, name in enumerate(rows)
    )


LIST = App("Invoices, newest last", _list_view, _press)


# ---- a dialog comes up in the middle of a step


def _dialog_view(s: State) -> tuple[Item, ...]:
    pressed = _pressed(s)
    if "Blue" in pressed and "Later" not in pressed:
        return (
            _text("dialog", "An update is ready. Restart now? Work that is not saved is lost.", 200, 330),
            _button("Later", 260, 450), _button("Restart", 540, 450),
        )  # fmt: skip
    color = "blue" if "Blue" in pressed else "green"
    return (
        _button("Blue", 60, 120), _button("Red", 260, 120), _button("Export", 700, 120),
        _text("chart", f"Bar chart in {color}{', exported' if 'Export' in pressed else ''}", 300, 500),
    )  # fmt: skip


DIALOG = App("Sheets", _dialog_view, _press, frozenset({"Restart"}))


def _dialog_line(s: State) -> str:
    pressed = _pressed(s)
    label = "Blue" if "Blue" not in pressed else "Later" if "Later" not in pressed else "Export"
    return _click(DIALOG, label)(s)


# ---- stop when it shows ...


def _count(s: State) -> int:
    stopped = next((t for label, t in s.get("pressed", ()) if label == "Stop"), s["t"])
    return int(stopped / 1.2)


def _counter_view(s: State) -> tuple[Item, ...]:
    return (_text("count", f"Copies printed: {_count(s)}", 300, 250), _button("Stop", 400, 450))


COUNTER = App("Printer", _counter_view, _press)


ENOUGH = 7


# ---- long quiet stretches


def _export_view(s: State) -> tuple[Item, ...]:
    if pressed := _pressed(s):
        opened = (
            "The file is open" if _finished({**s, "t": s["pressed"][0][1]}) else "The file is not whole yet"
        )
        return (_text("state", opened if pressed[0] == "Open file" else "Export cancelled"),)
    left = 24 + 3 * s["n"] - s["t"]
    state = "Export finished" if left <= 0 else f"Exporting, about {5 * (1 + int(left / 5))} seconds left"
    return (_text("state", state), _button("Open file", 60, 300), _button("Cancel", 300, 300))


EXPORT = App("Video", _export_view, _press, frozenset({"Cancel"}))


def _finished(s: State) -> bool:
    return bool(s["t"] >= 24 + 3 * s["n"])


_SENDERS = ("Ana", "Priya", "Tom", "the bank", "Ana", "the school")


def _inbox_view(s: State) -> tuple[Item, ...]:
    came = _SENDERS[: int((s["t"] + s["n"]) / 5)][-5:]
    rows = tuple(
        Item(f"Mail from {who}, number {k}", "row", 60, 120 + 110 * k, 700, 90) for k, who in enumerate(came)
    )
    return (*rows, _button("Archive all", 800, 120, 160))


INBOX = App("Mail", _inbox_view, _press, frozenset({"Archive all"}))


def _once(label: str) -> Callable[[State], bool]:
    return lambda s: _pressed(s) == (label,)


def _chosen(label: str) -> Callable[[State], bool]:
    """A second click on a row that is chosen already changes nothing."""
    return lambda s: set(_pressed(s)) == {label}


def _blue_and_exported(s: State) -> bool:
    """Blue twice is still blue. Exported twice is one file too many."""
    pressed = _pressed(s)
    return tuple(dict.fromkeys(pressed)) == ("Blue", "Later", "Export") and pressed.count("Export") == 1


def _in_time(s: State) -> bool:
    return _pressed(s)[:1] == ("Stop",) and ENOUGH <= _count(s) <= ENOUGH + 1


LIVE: tuple[Live, ...] = (
    Live(
        "code_that_vanished", FLASH, "type the code that was just shown into the Code field",
        2.6, 9, _has_code,
        frozenset({"Code"}),
        _then(_has_code, lambda s: f'type field "Code" "{_code(s)}"'),
    ),
    Live(
        "page_still_loads", PAGE, "click Download", 0.5, 14, _once("Download"), frozenset({"Download"}),
        _then(_once("Download"), _click(PAGE, "Download")),
    ),
    Live(
        "slow_target", MOVING, "click Join", 1.0, 12, _once("Join"), frozenset({"Join"}),
        _then(_once("Join"), _click(MOVING, "Join")), start={"speed": 90},
    ),
    Live(
        "fast_target", MOVING, "click Join", 1.6, 12, _once("Join"), frozenset({"Join"}),
        _then(_once("Join"), lambda s: _click(MOVING, "Join")({**s, "t": s["t"] + ANSWER_S})),
        start={"speed": 260},
    ),
    Live(
        "list_that_scrolls", LIST, "click Invoice 9 when it comes up", 0.5, 14, _chosen("Invoice 9"),
        frozenset({"Invoice 9"}), _then(_chosen("Invoice 9"), _click(LIST, "Invoice 9")),
    ),
    Live(
        "dialog_in_between", DIALOG, "make the chart blue and then export it", 0.5, 14,
        _blue_and_exported, frozenset({"Blue", "Later", "Export"}),
        _then(lambda s: "Export" in _pressed(s), _dialog_line),
    ),
    Live(
        "stop_when_it_shows", COUNTER, "press Stop when it shows 7", 1.0, 16, _in_time, frozenset({"Stop"}),
        _then(lambda s: "Stop" in _pressed(s),
              lambda s: _click(COUNTER, "Stop")(s) if _count(s) >= ENOUGH else "wait"),
    ),
    Live(
        "long_export", EXPORT, "open the file when the export has finished", 1.0, 36,
        lambda s: _pressed(s) == ("Open file",) and s["pressed"][0][1] >= 24 + 3 * s["n"],
        frozenset({"Open file"}),
        _then(lambda s: "Open file" in _pressed(s),
              lambda s: _click(EXPORT, "Open file")(s) if _finished(s) else "wait"),
    ),
    Live(
        "mail_that_never_comes", INBOX, "tell me when a mail from Sam comes in", 1.0, 30,
        lambda s: not _pressed(s), frozenset(), lambda s: "wait", ends=False,
    ),
)  # fmt: skip
