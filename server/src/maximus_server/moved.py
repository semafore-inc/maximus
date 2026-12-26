"""Tells a button that moved from another one of the same name. A banner may push the whole page down."""

from __future__ import annotations

from .controls import Control
from .messages import Action
from .rules import plain
from .tasks import is_again


def has_moved(
    action: Action, earlier: Action, before: tuple[Control, ...] | None, now: tuple[Control, ...] | None
) -> bool:
    """Whether a click is meant for the same button as an ``earlier`` one, although it is somewhere else now.

    ``before`` and ``now`` are the controls of the two pictures. If there are as many of that name as before,
    the first is still the first. Without the names, or if one came or went, it counts as another one.
    """
    if not is_again(action, earlier) or not before or not now:
        return False
    was, there = _named_like(earlier, before), _named_like(earlier, now)
    return bool(was) and len(was) == len(there) and _nearest(earlier, was) == _nearest(action, there)


def _named_like(action: Action, controls: tuple[Control, ...]) -> list[Control]:
    """The controls with the name of this step, from the top to the bottom."""
    name = plain(action.target.label) if action.target is not None else ""
    return sorted((c for c in controls if name and plain(c.label) == name), key=lambda c: (c.y, c.x))


def _nearest(action: Action, controls: list[Control]) -> int:
    x, y = action.x or 0, action.y or 0
    return min(range(len(controls)), key=lambda n: (controls[n].x - x) ** 2 + (controls[n].y - y) ** 2)
