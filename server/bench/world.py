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

    @property
    def center(self) -> tuple[int, int]:
        """The middle of the box."""
        return self.x + self.w // 2, self.y + self.h // 2

    def holds(self, x: int, y: int) -> bool:
        """Whether a point is inside."""
        return self.x <= x <= self.x + self.w and self.y <= y <= self.y + self.h


@dataclass(frozen=True)
class App:
    """A made-up app: what a state looks like, and what using a control does to it."""

    title: str
    view: Callable[[State], tuple[Item, ...]]
    use: Callable[[State, str, Action], State]


def at(app: App, state: State, x: int, y: int) -> Item | None:
    """The control under a point, as the real app would report it."""
    hits = [i for i in app.view(state) if i.role != "text" and i.holds(x, y)]
    return min(hits, key=lambda i: i.w * i.h, default=None)


def perform(app: App, state: State, action: Action) -> tuple[State, str]:
    """Carries out an action. A control that is not the one named is left alone, as on the device."""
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


_drawn: dict[tuple[str, str], Image.Image] = {}


def draw(app: App, state: State, mark: str = "") -> bytes:
    """The screen as a PNG.

    ``mark`` colours four pixels in a corner. Pictures with different marks look the same and are different,
    so a model server cannot answer from what it remembers of an earlier run.
    """
    key = (app.title, repr(sorted(state.items())))
    if key not in _drawn:
        _drawn[key] = _draw(app, state)
    image = _drawn[key]
    if mark:
        image = image.copy()
        color = hashlib.sha256(mark.encode()).digest()
        for n in range(4):
            image.putpixel((WIDTH - 1 - n, HEIGHT - 1), (color[3 * n], color[3 * n + 1], color[3 * n + 2]))
    out = io.BytesIO()
    image.save(out, "PNG", compress_level=1)  # quick, because this happens while a model is being timed
    return out.getvalue()


def _draw(app: App, state: State) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), "#eceef1")
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, WIDTH, 36), fill="#d5d9df")
    pen.text((WIDTH // 2, 18), app.title, fill="#222", font=_font(18), anchor="mm")
    for item in app.view(state):
        _draw_item(pen, item)
    return image


def _draw_item(pen: ImageDraw.ImageDraw, item: Item) -> None:
    left, top = item.x * WIDTH // 1000, item.y * HEIGHT // 1000
    right, bottom = left + item.w * WIDTH // 1000, top + item.h * HEIGHT // 1000
    middle = (top + bottom) // 2
    if item.role == "text":
        pen.text((left, top), item.value or item.label, fill="#222", font=_font(18))
        return
    fill = item.fill or ("#2f6fde" if item.on else "#ffffff")
    ink = "#ffffff" if item.on and not item.fill else "#222222"
    pen.rounded_rectangle(
        (left, top, right, bottom), 6, fill=fill, outline="#8a919c", width=3 if item.on else 1
    )
    if item.role == "field":
        pen.text((left, top - 24), item.label, fill="#444", font=_font(16))
        pen.text((left + 10, middle), item.value, fill="#222", font=_font(18), anchor="lm")
    else:
        pen.text(((left + right) // 2, middle), item.label, fill=ink, font=_font(18), anchor="mm")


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


CHART = App("Sheets", _chart_view, _chart_use)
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


MAIL = App("Mail", _mail_view, _mail_use)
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
    if chosen and (label == "Delete" or action.keys in (("delete",), ("cmd", "backspace"))):
        return {**s, "files": tuple(f for f in files if f != chosen), "chosen": None}
    if label == "Share" and chosen:
        return {**s, "shared": chosen}
    return s


FILES = App("Files", _files_view, _files_use)
FILES_START: State = {"files": FILES_NAMES}
