"""Tells a button that moved from another one of the same name. A banner may push the whole page down."""

from __future__ import annotations

from collections import Counter

from .controls import Control
from .messages import Action
from .rules import plain
from .tasks import SAME_PLACE, is_again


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


def is_one_more(
    action: Action, earlier: Action, before: tuple[Control, ...] | None, now: tuple[Control, ...] | None
) -> bool:
    """Whether a click goes to a control of the same name that came up after the ``earlier`` one.

    At this place there was none. All others of that name are where they were, and so is everything that has a
    name of its own. Otherwise the page may have moved, and this may be the old one. Without the names, nobody
    knows.
    """
    if not is_again(action, earlier) or not before or not now:
        return False
    was, there = _named_like(earlier, before), _named_like(earlier, now)
    if not was or len(there) <= len(was):
        return False
    hit = there[_nearest(action, there)]
    if not _is_at(hit, action.x or 0, action.y or 0) or any(_is_at(hit, one.x, one.y) for one in was):
        return False
    stayed = all(any(_is_at(one, old.x, old.y) for one in there) for old in was)
    old, new = _single(before), _single(now)
    return stayed and all(_is_at(new[name], old[name].x, old[name].y) for name in old.keys() & new.keys())


def may_hit(action: Action, controls: tuple[Control, ...]) -> tuple[Control, ...]:
    """The controls that a click may be meant for: the nearest one of its name, and all that is there."""
    named = _named_like(action, controls)
    nearest = (named[_nearest(action, named)],) if named else ()
    return (*nearest, *(one for one in controls if _is_at(one, action.x or 0, action.y or 0)))


def moved_together(
    control: Control, was: Control, before: tuple[Control, ...], now: tuple[Control, ...]
) -> bool:
    """Whether a page moved as a whole, and took this control from where it ``was`` to where it is.

    All that had a name of its own is still there, at the old place or as far away from it as this one, and at
    least one other control moved with it. Another dialog may have a button of the same name, but not that.
    """
    old, new = _single(before), _single(now)
    others = old.keys() - {plain(was.label)}
    if not others <= new.keys():
        return False
    x, y = control.x - was.x, control.y - was.y
    moved = [_is_at(new[name], old[name].x + x, old[name].y + y) for name in others]
    stayed = [_is_at(new[name], old[name].x, old[name].y) for name in others]
    return any(moved) and all(map(max, moved, stayed))


def stands_at(control: Control, action: Action) -> bool:
    """Whether a control is where this step goes."""
    return action.x is not None and action.y is not None and _is_at(control, action.x, action.y)


def _single(controls: tuple[Control, ...]) -> dict[str, Control]:
    """The controls whose name no other one has."""
    often = Counter(plain(one.label) for one in controls)
    return {plain(one.label): one for one in controls if plain(one.label) and often[plain(one.label)] == 1}


def _is_at(control: Control, x: int, y: int) -> bool:
    return max(abs(control.x - x), abs(control.y - y)) <= SAME_PLACE


def _named_like(action: Action, controls: tuple[Control, ...]) -> list[Control]:
    """The controls with the name of this step, from the top to the bottom."""
    name = plain(action.target.label) if action.target is not None else ""
    return sorted((c for c in controls if name and plain(c.label) == name), key=lambda c: (c.y, c.x))


def _nearest(action: Action, controls: list[Control]) -> int:
    x, y = action.x or 0, action.y or 0
    return min(range(len(controls)), key=lambda n: (controls[n].x - x) ** 2 + (controls[n].y - y) ** 2)
