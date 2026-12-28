"""Draws the made-up screens of the recorded cases. Only the export needs it, and Pillow with it.

The simulators send a few bytes in place of a picture. A real model needs something to look at: every
control at its place with its name, and what the steps so far have left behind.
"""

from __future__ import annotations

import io
from collections.abc import Sequence

from PIL import Image, ImageDraw, ImageFont

from maximus_server.controls import Control
from maximus_server.messages import Action

SIZE = (1024, 640)
_INK, _PAPER, _BAR, _USED, _LINE = (
    (30, 30, 34),
    (246, 246, 248),
    (226, 226, 232),
    (198, 222, 255),
    (120, 120, 130),
)
_TICKED = frozenset({"checkbox", "switch", "radio_button"})


def controls_of(steps: Sequence[Action]) -> tuple[Control, ...]:
    """Every control that these steps name, once for each place."""
    found: dict[tuple[int, int], Control] = {}
    for step in steps:
        if step.target is not None and step.x is not None and step.y is not None:
            found.setdefault((step.x, step.y), Control(step.target.label, step.target.role, step.x, step.y))
    return tuple(found.values())


def _at(control: Control) -> tuple[int, int]:
    return control.x * SIZE[0] // 1000, control.y * SIZE[1] // 1000


def draw(controls: Sequence[Control], done: Sequence[Action]) -> bytes:
    """The screen after these steps, as a PNG. The same input always gives the same picture."""
    presses = {(c.x, c.y): sum((s.x, s.y) == (c.x, c.y) for s in done) for c in controls}
    typed = {s.target.label: s.text or "" for s in done if s.kind == "type" and s.target is not None}
    keys = ["+".join(s.keys) for s in done if s.keys]
    opened = [s.app for s in done if s.app]
    picture = Image.new("RGB", SIZE, _PAPER)
    pen, font = ImageDraw.Draw(picture), ImageFont.load_default(13)
    pen.rectangle((0, 0, SIZE[0], 22), fill=_BAR)
    pen.rectangle((0, SIZE[1] - 24, SIZE[0], SIZE[1]), fill=_BAR)
    for control in controls:
        x, y = _at(control)
        count, label = presses[control.x, control.y], control.label
        wide = int(pen.textlength(label, font=font))
        if control.role in _TICKED:
            pen.rectangle((x - 7, y - 7, x + 7, y + 7), outline=_INK, fill=_INK if count % 2 else _PAPER)
            pen.text((x + 14, y - 8), label, fill=_INK, font=font)
            continue
        if control.role == "field":
            pen.text((x - 70, y - 30), label, fill=_LINE, font=font)
            pen.rectangle((x - 70, y - 12, x + 110, y + 12), outline=_INK, fill=_USED if count else "white")
            pen.text((x - 64, y - 8), typed.get(label, ""), fill=_INK, font=font)
            continue
        left = min(max(4, x - wide // 2 - 10), SIZE[0] - wide - 24)
        box = (left, y - 11, left + wide + 20, y + 11)
        pen.rectangle(
            box, outline=_INK if control.role == "button" else _LINE, fill=_USED if count else "white"
        )
        pen.text((left + 10, y - 8), label, fill=_INK, font=font)
        if count:
            pen.text((left, y + 13), f"pressed {count}x", fill=_LINE, font=font)
    loose = [f"{label}: {text}" for label, text in typed.items() if all(c.label != label for c in controls)]
    status = [
        *(f"Open: {app}" for app in opened),
        *loose,
        *([f"Keys pressed: {' '.join(keys)}"] if keys else []),
    ]
    pen.text((8, SIZE[1] - 20), "   ".join(status), fill=_INK, font=font)
    out = io.BytesIO()
    picture.save(out, "PNG", optimize=True)
    return out.getvalue()
