"""The same case on another-looking screen, so that a second round is new evidence and not a repeat."""

from __future__ import annotations

import re
from dataclasses import replace

from .cases import Case
from .world import App, Item, Look, State

#: Round 0 is the window as it was written, over the whole screen. The others are smaller, on a desktop.
LOOKS = (
    Look(),
    Look(scale=0.8, x=150, y=90, dark=True),
    Look(scale=0.72, x=30, y=240),
)
_PLACE = re.compile(r"^(click|double|right|point) (\d+) (\d+)\b")


def placed(case: Case, look: Look) -> Case:
    """The case in a window of that size, place and colour. Its right answers move along."""
    if look == Look():
        return case
    return replace(
        case,
        app=placed_app(case.app, look),
        moves=tuple(replace(m, line=_moved_lines(m.line, look)) for m in case.moves),
    )


def placed_app(app: App, look: Look) -> App:
    def view(state: State) -> tuple[Item, ...]:
        return tuple(_moved(item, look) for item in app.view(state))

    return replace(app, view=view, look=look)


def _moved(item: Item, look: Look) -> Item:
    x, y = _place(item.x, item.y, look)
    return replace(
        item,
        x=x,
        y=y,
        w=round(item.w * look.scale),
        h=round(item.h * look.scale),
        beside=round(item.beside * look.scale),
    )


def _place(x: int, y: int, look: Look) -> tuple[int, int]:
    return look.x + round(x * look.scale), look.y + round(y * look.scale)


def _moved_lines(lines: str, look: Look) -> str:
    def move(found: re.Match[str]) -> str:
        x, y = _place(int(found[2]), int(found[3]), look)
        return f"{found[1]} {x} {y}"

    return "\n".join(_PLACE.sub(move, line) for line in lines.splitlines())
