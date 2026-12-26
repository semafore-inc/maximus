"""Whether the screen has changed so much that a step may hit something else than the model saw.

With pictures of which only the changed areas come, a clock or a caret that blinks can be told from another
window. Without them, any difference counts.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise

from .messages import Action
from .seeing import Area, Frame

#: So much of the screen may change, in total, without another window or a dialog. In parts of all of it.
SMALL = 0.02
#: How close to the place of a step a change matters, in thousandths of the picture.
NEAR = 25


def _touches(area: Area, x: int, y: int) -> bool:
    right, bottom = area.x + area.width, area.y + area.height
    return area.x - NEAR <= x <= right + NEAR and area.y - NEAR <= y <= bottom + NEAR


def _covered(areas: Iterable[Area]) -> int:
    """How much of the picture these areas cover. A clock that moves on ten times covers its place once."""
    shapes = {(a.x, a.y, a.x + a.width, a.y + a.height) for a in areas}
    edges = sorted({edge for left, _, right, _ in shapes for edge in (left, right)})
    total = 0
    for left, right in pairwise(edges):
        down_to = high = 0
        for top, bottom in sorted((t, b) for x, t, end, b in shapes if x <= left < end):
            high += max(0, bottom - max(top, down_to))
            down_to = max(down_to, bottom)
        total += high * (right - left)
    return total


def has_changed(saw: Frame, now: Frame, action: Action) -> bool:
    """Whether this step may mean something else on the newer picture."""
    if saw is now:
        return False
    if saw.display != now.display:
        return True
    if saw.data == now.data:
        return False
    if now.areas is None or not now.since <= saw.number < now.number:
        return True
    areas = [area for area in now.areas if area.number > saw.number]
    if _covered(areas) > SMALL * 1_000_000:
        return True
    places = [
        (x, y) for x, y in ((action.x, action.y), (action.x2, action.y2)) if x is not None and y is not None
    ]
    return any(_touches(area, x, y) for area in areas for x, y in places)
