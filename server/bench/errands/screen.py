"""What the made-up apps show, and how it is drawn."""

from __future__ import annotations

import io
from dataclasses import dataclass, replace

from PIL import Image, ImageDraw

from ..world import HEIGHT, WIDTH, Item, Look
from .box import INSET, Box, font, lines

LINE = 1.5  #: The height of a line of text, compared with the size of its letters.
#: The usual look, and a smaller dark window, so that a second round is new evidence.
VIEWS = (Look(), Look(scale=0.86, x=90, y=60, dark=True))


@dataclass(frozen=True)
class Thing(Item):
    """Something in a window. ``label`` is its name for the computer, which may differ from what is drawn."""

    key: str = ""  #: What the app calls it.
    drawn: str | None = None  #: The text on it, if that is not its name.
    box: Box | None = None  #: For a field.
    focus: bool = False
    layer: int = 0  #: A menu lies over the rest.
    named: bool = True  #: Whether the computer tells its name. A line in a chat has none.


@dataclass(frozen=True)
class _Colors:
    window: str
    bar: str
    ink: str
    soft: str
    control: str
    edge: str
    marked: str


_LIGHT = _Colors("#f4f5f7", "#d5d9df", "#1f2328", "#5b626c", "#ffffff", "#a4abb5", "#b5d2fb")
_DARK = _Colors("#24272c", "#34383f", "#eceef1", "#a9b0ba", "#383d45", "#6d747f", "#2d5490")
_CHOSEN, _DESK = "#2f6fde", "#5b7a99"


def seen(thing: Thing, look: Look) -> Thing:
    """The thing where it is in the picture."""
    return replace(
        thing,
        x=round(look.x + thing.x * look.scale), y=round(look.y + thing.y * look.scale),
        w=round(thing.w * look.scale), h=round(thing.h * look.scale),
        size=max(8, round(thing.size * look.scale)),
    )  # fmt: skip


def room(thing: Thing) -> float:
    """How many pixels its text has across."""
    return thing.w * WIDTH / 1000 - 2 * INSET


def top_of_text(thing: Thing) -> float:
    """Where the first line begins, in pixels below the top of the field. One line stands in the middle."""
    high, line = thing.h * HEIGHT / 1000, thing.size * LINE
    return INSET if high > 3 * line else (high - line) / 2


def paint(title: str, things: tuple[Thing, ...], look: Look) -> Image.Image:
    """The picture of a window, with everything that already is where it will be seen."""
    colors = _DARK if look.dark else _LIGHT
    image = Image.new("RGB", (WIDTH, HEIGHT), _DESK)
    pen = ImageDraw.Draw(image)
    left, top = look.x * WIDTH // 1000, look.y * HEIGHT // 1000
    right, bottom = left + round(WIDTH * look.scale), top + round(HEIGHT * look.scale)
    size = round(17 * look.scale)
    pen.rectangle((left, top, right, bottom), fill=colors.window)
    pen.rectangle((left, top, right, top + 2 * size), fill=colors.bar)
    pen.text(((left + right) // 2, top + size), title, fill=colors.ink, font=font(size), anchor="mm")
    for thing in sorted(things, key=lambda t: t.layer):
        _paint(pen, thing, colors)
    return image


def as_png(image: Image.Image) -> bytes:
    """The picture as it is sent."""
    out = io.BytesIO()
    image.save(out, "PNG", compress_level=1)
    return out.getvalue()


def _paint(pen: ImageDraw.ImageDraw, thing: Thing, colors: _Colors) -> None:
    left, top = thing.x * WIDTH // 1000, thing.y * HEIGHT // 1000
    right, bottom = left + thing.w * WIDTH // 1000, top + thing.h * HEIGHT // 1000
    letters, text = font(thing.size), thing.label if thing.drawn is None else thing.drawn
    if thing.role == "text" and not thing.fill:
        pen.multiline_text((left, top), text, fill=colors.ink, font=letters, spacing=thing.size * 0.4)
        return
    if thing.role == "checkbox":
        pen.rectangle(
            (left, top, right, bottom), fill=_CHOSEN if thing.on else colors.control, outline=colors.edge
        )
        if thing.on:
            pen.text(
                ((left + right) // 2, (top + bottom) // 2), "x", fill="#ffffff", font=letters, anchor="mm"
            )
        pen.text((right + 8, (top + bottom) // 2), text, fill=colors.ink, font=letters, anchor="lm")
        return
    around = thing.fill if thing.role == "text" else colors.edge
    edge, wide = (_CHOSEN, 3) if thing.focus else (around, 1)
    fill = _CHOSEN if thing.on else thing.fill or colors.control
    pen.rounded_rectangle((left, top, right, bottom), 6, fill=fill, outline=edge, width=wide)
    if thing.box is not None:
        _paint_box(pen, thing, thing.box, (left, top), text, colors)
        return
    ink = "#ffffff" if thing.on else "#1f2328" if thing.fill else colors.ink
    if thing.role in ("row", "menuitem", "text"):
        pen.multiline_text((left + INSET, (top + bottom) // 2), text, fill=ink, font=letters, anchor="lm")
    else:
        pen.text(((left + right) // 2, (top + bottom) // 2), text, fill=ink, font=letters, anchor="mm")


def _paint_box(
    pen: ImageDraw.ImageDraw, thing: Thing, box: Box, corner: tuple[int, int], hint: str, colors: _Colors
) -> None:
    letters, line = font(thing.size), thing.size * LINE
    left, top = corner[0] + INSET, corner[1] + top_of_text(thing)
    if not box.text:
        pen.text((left, top), hint, fill=colors.soft, font=letters)
    first, last = box.chosen
    for number, part in enumerate(lines(box.text, room(thing), thing.size)):
        y = top + number * line
        start, end = max(first, part.start), min(last, part.end)
        if thing.focus and start < end:
            begin = left + letters.getlength(box.text[part.start : start])
            stop = left + letters.getlength(box.text[part.start : end])
            pen.rectangle((begin, y - 1, stop, y + line - 3), fill=colors.marked)
        pen.text((left, y), box.text[part.start : part.end].rstrip("\n"), fill=colors.ink, font=letters)
        if thing.focus and first == last and part.start <= box.at <= part.end:
            x = left + letters.getlength(box.text[part.start : box.at])
            pen.line((x, y, x, y + thing.size * 1.2), fill=colors.ink, width=2)
