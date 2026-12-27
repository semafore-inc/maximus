"""Whether the screen has changed so much that a step may hit something else than the model saw.

With pictures of which only the changed areas come, a clock or a caret that blinks can be told from another
window. Without them, any difference counts.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from itertools import pairwise

from .messages import Action
from .seeing import Area, Frame

#: So much of the screen may change, in total, without another window or a dialog. In parts of all of it.
SMALL = 0.02
#: How close to the place of a step a change matters, in thousandths of the picture.
NEAR = 25
#: What a step does shows in one or two pictures. What changes more often for each step moves by itself.
MOVES = 2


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


def moved_by_itself(before: Frame, now: Frame, steps: int, *, since: int = 0) -> bool:
    """Whether only places changed that move without any step: a clock, a caret or a film.

    They moved ``before`` too, after the picture number ``since``, or far more often than ``steps`` went out.
    """
    if now.areas is None:
        return False  # nobody knows
    earlier = {_place(a) for a in now.areas if since < a.number <= before.number}
    earlier |= {_place(a) for a in before.areas or () if a.number > since}
    new = Counter(_place(a) for a in now.areas if a.number > before.number)
    return all(place in earlier or often > MOVES * steps for place, often in new.items())


def only_ticks(saw: int, now: Frame, first: Frame, steps: Sequence[int]) -> bool:
    """Whether all that is new since the picture ``saw`` is a clock or the like, and no effect of a step.

    A clock ticked before the ``first`` step of the request too, and more often than ``steps`` can explain,
    before it or in all. They are given by their pictures. One change says nothing: a switch that is turned
    twice changes in the same place both times. In a film that fills much of the screen, no effect stands out.
    """
    if now.areas is None or saw < now.since:
        return False  # nobody knows
    earlier = {area for area in first.areas or () if area.number <= first.number}
    before = Counter(map(_place, earlier))
    often = Counter(map(_place, earlier.union(now.areas)))
    ran_before = sum(number < first.number for number in steps)

    def ticks(place: tuple[int, int, int, int]) -> bool:
        by_itself = before[place] > MOVES * (ran_before + 1) or often[place] > MOVES * max(1, len(steps))
        return before[place] > 0 and by_itself

    new = [area for area in now.areas if area.number > saw]
    return bool(new) and all(map(ticks, map(_place, new))) and _covered(new) <= SMALL * 1_000_000


def _place(area: Area) -> tuple[int, int, int, int]:
    return area.x, area.y, area.width, area.height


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
