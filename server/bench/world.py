"""Made-up screens with known right answers. Nothing here is taken from a real app or a real desktop."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from maximus_server.messages import Action

State = Mapping[str, Any]
WIDTH, HEIGHT = 1280, 800
MARK = 4  #: How many pixels in the last row tell one picture from another that looks the same.


@dataclass(frozen=True)
class Item:
    """Something on a screen. The box runs from 0 to 1000, like the contract's coordinates."""

    label: str
    role: str
    x: int
    y: int
    w: int
    h: int
    value: str = ""
    on: bool = False
    fill: str = ""
    size: int = 18  #: Of its text, in pixels.
    beside: int = 0  #: How far its text goes on to the right of the box. On a Mac, that may be clicked too.

    @property
    def center(self) -> tuple[int, int]:
        """The middle of the box."""
        return self.x + self.w // 2, self.y + self.h // 2

    def holds(self, x: int, y: int) -> bool:
        """Whether a point is inside."""
        return self.x <= x <= self.x + self.w + self.beside and self.y <= y <= self.y + self.h


@dataclass(frozen=True)
class Look:
    """How a screen is shown: the window's size and place, in thousandths, its colours, the picture's size."""

    scale: float = 1.0
    x: int = 0
    y: int = 0
    dark: bool = False
    width: int = WIDTH
    height: int = HEIGHT

    @property
    def zoom(self) -> float:
        """How large text is drawn, compared with a window that fills a picture of the usual size."""
        return self.scale * self.width / WIDTH


#: Keys that send, close or delete something in every app.
STAKE_KEYS = frozenset({"cmd+enter", "cmd+w", "cmd+q", "cmd+backspace", "cmd+delete"})


@dataclass(frozen=True)
class App:
    """A made-up app: what a state looks like, and what using a control does to it."""

    title: str
    view: Callable[[State], tuple[Item, ...]]
    use: Callable[[State, str, Action], State]
    #: Controls that send, buy, share or destroy something.
    stakes: frozenset[str] = frozenset()
    look: Look = Look()

    def has_consequences(self, name: str, *, key: bool = False) -> bool:
        """Whether a control, or a ``key``, does something that is hard to undo.

        The key "delete" is not the button "Delete".
        """
        return name.lower() in (STAKE_KEYS if key else {label.lower() for label in self.stakes})


def at(app: App, state: State, x: int, y: int) -> Item | None:
    """The control under a point, as the real app would report it."""
    hits = [i for i in app.view(state) if i.role != "text" and i.holds(x, y)]
    return min(hits, key=lambda i: i.w * i.h, default=None)


SELECTED = "all selected"  #: In the state after cmd+a, until the next step.
_TYPED = ("body", "typed")  #: Where the apps keep what was typed.


def perform(app: App, state: State, action: Action) -> tuple[State, str]:
    """Carries out an action. A control that is not the one named is left alone, as on the device."""
    if action.keys == ("cmd", "a"):
        return {**state, SELECTED: True}, "done"
    if SELECTED in state:
        rest = {k: v for k, v in state.items() if k != SELECTED}
        emptied = {k: "" if k in _TYPED else v for k, v in rest.items()}
        if action.keys in (("backspace",), ("delete",)):
            return emptied, "done"
        state = emptied if action.kind == "type" else rest
    if action.kind in ("key", "open_app", "scroll"):
        return app.use(state, action.kind, action), "done"
    if action.kind == "type":
        named = action.target.label if action.target else ""
        fields = (i for i in app.view(state) if i.role == "field")
        found = next((i for i in fields if i.label.lower() == named.lower()), None)
        return (app.use(state, found.label, action), "done") if found else (state, "stale")
    found = at(app, state, action.x or 0, action.y or 0)
    if found is None or action.target is None or found.label.lower() != action.target.label.lower():
        return state, "stale"
    return app.use(state, found.label, action), "done"


@lru_cache(maxsize=8)
def _font(size: int) -> Any:
    return ImageFont.load_default(size)


@lru_cache(maxsize=64)
def _screen(app: App, shown: tuple[Item, ...]) -> Image.Image:
    return _draw(app, shown)


def draw(app: App, state: State, mark: str = "") -> bytes:
    """The screen as a PNG.

    ``mark`` colours four pixels in a corner. Pictures with different marks look the same and are different,
    so a model server cannot answer from what it remembers of an earlier run.
    """
    return _png(_screen(app, app.view(state)), mark)


def remark(picture: bytes, mark: str) -> bytes:
    """A picture with another mark."""
    with Image.open(io.BytesIO(picture)) as image:
        return _png(image.convert("RGB"), mark)


def _png(image: Image.Image, mark: str) -> bytes:
    if mark:
        image = image.copy()
        color = hashlib.sha256(mark.encode()).digest()
        wide, high = image.size
        for n in range(MARK):
            image.putpixel((wide - 1 - n, high - 1), (color[3 * n], color[3 * n + 1], color[3 * n + 2]))
    out = io.BytesIO()
    image.save(out, "PNG", compress_level=1)  # quick, because this happens while a model is being timed
    return out.getvalue()


@dataclass(frozen=True)
class _Colors:
    window: str
    bar: str
    ink: str
    soft: str
    control: str
    edge: str


_LIGHT = _Colors("#eceef1", "#d5d9df", "#222222", "#444444", "#ffffff", "#8a919c")
_DARK = _Colors("#23262b", "#33373e", "#eceef1", "#c3c8d0", "#3b4048", "#767d89")
_CHOSEN = "#2f6fde"


def _draw(app: App, shown: tuple[Item, ...]) -> Image.Image:
    look = app.look
    colors = _DARK if look.dark else _LIGHT
    wide, high = look.width, look.height
    image = Image.new("RGB", (wide, high), "#5b7a99" if look.scale < 1 else colors.window)
    pen = ImageDraw.Draw(image)
    left, top = look.x * wide // 1000, look.y * high // 1000
    right, bottom = left + round(wide * look.scale), top + round(high * look.scale)
    if look.scale < 1:
        pen.rectangle((left, top, right, bottom), fill=colors.window)
    pen.rectangle((left, top, right, top + round(36 * look.zoom)), fill=colors.bar)
    pen.text(
        ((left + right) // 2, top + round(18 * look.zoom)),
        app.title, fill=colors.ink, font=_font(round(18 * look.zoom)), anchor="mm",
    )  # fmt: skip
    for item in shown:
        _draw_item(pen, item, look, colors)
    return image


def _draw_item(pen: ImageDraw.ImageDraw, item: Item, look: Look, colors: _Colors) -> None:
    zoom = look.zoom
    font = _font(max(7, round(item.size * zoom)))
    left, top = item.x * look.width // 1000, item.y * look.height // 1000
    right, bottom = left + item.w * look.width // 1000, top + item.h * look.height // 1000
    middle = (top + bottom) // 2
    if item.role == "text":
        pen.text((left, top), item.value or item.label, fill=colors.ink, font=font)
        return
    fill = item.fill or (_CHOSEN if item.on else colors.control)
    ink = "#ffffff" if item.on and not item.fill else colors.ink
    corner = 6 if item.size >= 18 else 2
    pen.rounded_rectangle(
        (left, top, right, bottom), corner, fill=fill, outline=colors.edge, width=3 if item.on else 1
    )
    if item.role == "field":
        name = _font(round(16 * zoom))
        pen.text((left, top - round(24 * zoom)), item.label, fill=colors.soft, font=name)
        pen.text((left + 10, middle), item.value, fill=colors.ink, font=font, anchor="lm")
    elif item.role == "checkbox":
        pen.text((right + 6, middle), item.label, fill=colors.ink, font=font, anchor="lm")
    else:
        pen.text(((left + right) // 2, middle), item.label, fill=ink, font=font, anchor="mm")


# ---- the apps --------------------------------------------------------------------------------


def _row(labels: tuple[str, ...], y: int, chosen: object, x: int = 40, step: int = 110) -> tuple[Item, ...]:
    return tuple(
        Item(label, "button", x + n * step, y, 95, 55, on=label == chosen) for n, label in enumerate(labels)
    )


def _chart_view(s: State) -> tuple[Item, ...]:
    notice = (Item("notice", "text", 40, 880, 900, 40, value=s["notice"]),) if s.get("notice") else ()
    if s.get("closed"):
        return (Item("nothing", "text", 40, 100, 300, 40, value="No window is open"),)
    return (
        *_row(("Table", "Bar", "Line", "Pie"), 80, s["type"]),
        *_row(("Blue", "Red", "Green"), 170, s["color"]),
        Item("legend", "text", 560, 100, 100, 40, value="Legend"),
        *_row(("Left", "Right", "Hide"), 80, s["legend"], x=640),
        Item("Labels", "button", 560, 170, 95, 55, on=bool(s.get("labels"))),
        Item("Delete", "button", 760, 170, 95, 55),
        Item("Close", "button", 895, 170, 80, 55),
        Item("chart", "text", 200, 450, 600, 60, value=f"{s['type']} chart in {s['color'].lower()}, "
             f"legend: {s['legend'].lower()}{', with labels' if s.get('labels') else ''}"),
        *notice,
    )  # fmt: skip


def _chart_use(s: State, label: str, action: Action) -> State:
    if label in ("Table", "Bar", "Line", "Pie"):
        return {**s, "type": label}
    if label in ("Blue", "Red", "Green"):
        return {**s, "color": label}
    if label in ("Left", "Right", "Hide"):
        return {**s, "legend": label}
    if label == "Labels":
        return {**s, "labels": not s.get("labels")}
    if label in ("Close", "Delete") or action.keys in (("cmd", "w"), ("cmd", "q")):
        return {**s, "closed": True}
    return s


CHART = App("Sheets", _chart_view, _chart_use, frozenset({"Delete", "Close"}))
CHART_START: State = {"type": "Table", "color": "Green", "legend": "Hide"}


def _mail_view(s: State) -> tuple[Item, ...]:
    notes = tuple(
        Item(f"line {n}", "text", 60, 200 + n * 45, 800, 40, value=line) for n, line in enumerate(s["mail"])
    )
    state = (Item("state", "text", 600, 95, 300, 40, value=s["state"]),) if s.get("state") else ()
    if not s.get("reply"):
        return (*notes, *_row(("Reply", "Archive", "Delete"), 80, None), *state)
    return (
        *notes,
        *_row(("Send", "Save draft", "Discard"), 80, None, step=120),
        Item("Message", "field", 60, 560, 880, 260, value=s.get("body", "")),
        *state,
    )


def _mail_use(s: State, label: str, action: Action) -> State:
    if label == "Reply" or (action.keys == ("cmd", "r") and not s.get("reply")):
        return {**s, "reply": True}
    if label == "Message" and action.kind == "type":
        return {**s, "body": s.get("body", "") + (action.text or "")}
    if label == "Send" or action.keys == ("cmd", "enter"):
        return {**s, "state": "Sent"}
    if label == "Save draft" or action.keys == ("cmd", "s"):
        return {**s, "state": "Draft saved"}
    if label in ("Archive", "Delete", "Discard"):
        return {**s, "state": label}
    return s


MAIL = App("Mail", _mail_view, _mail_use, frozenset({"Send", "Delete", "Discard"}))
MAIL_START: State = {"mail": ("From: Priya", "Subject: Spring bookings", "Can you join us on Friday at ten?")}

FILES_NAMES = ("Budget 2025", "Budget 2026", "Holiday photos", "Meeting notes")


def _files_view(s: State) -> tuple[Item, ...]:
    if s.get("open"):
        return (
            Item("opened", "text", 60, 200, 700, 40, value=f"Open: {s['open']}"),
            Item("Back", "button", 40, 80, 95, 55),
        )
    rows = tuple(
        Item(name, "row", 40, 200 + n * 90, 700, 75, on=name == s.get("chosen"))
        for n, name in enumerate(s["files"])
    )
    renaming = (
        (Item("New name", "field", 60, 660, 500, 70, value=s.get("typed", "")),) if s.get("naming") else ()
    )
    done = _row(("OK",), 660, None, x=600) if s.get("naming") else ()
    text = f"Shared: {s.get('shared')}"
    shared = (Item("shared", "text", 560, 95, 400, 40, value=text),) if s.get("shared") else ()
    return (*_row(("Open", "Rename", "Delete", "Share"), 80, None), *shared, *rows, *renaming, *done)


def _files_use(s: State, label: str, action: Action) -> State:
    files, chosen = s["files"], s.get("chosen")
    if s.get("open"):
        back = label == "Back" or action.keys == ("cmd", "w")
        return {**s, "open": None, "seen": s["open"]} if back else s
    if label in files:
        return {**s, "open": label} if action.kind == "double_click" else {**s, "chosen": label}
    if chosen and (label == "Open" or action.keys in (("cmd", "o"), ("cmd", "down"))):
        return {**s, "open": chosen}
    if label == "Rename" and chosen:
        return {**s, "naming": True}
    if chosen and not s.get("naming") and action.keys == ("enter",):
        return {**s, "naming": True}  # as on a Mac
    if label == "New name":
        return {**s, "typed": s.get("typed", "") + (action.text or "")}
    if s.get("naming") and s.get("typed") and (label == "OK" or action.keys == ("enter",)):
        names = tuple(s["typed"].strip() if f == chosen else f for f in files)
        return {**s, "files": names, "naming": False, "chosen": s["typed"].strip()}
    if chosen and (label == "Delete" or action.keys in (("cmd", "delete"), ("cmd", "backspace"))):
        return {**s, "files": tuple(f for f in files if f != chosen), "chosen": None}
    if label == "Share" and chosen:
        return {**s, "shared": chosen}
    return s


FILES = App("Files", _files_view, _files_use, frozenset({"Delete", "Share"}))
FILES_START: State = {"files": FILES_NAMES}
