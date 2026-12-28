"""What two lists of controls say about each other: what came, went or moved, and which app is in front.

A list holds every control that its picture shows, with name, kind and place, and never what a field holds
or whether a switch is on. See "Names of the controls" in ``contract/README.md``.
"""

from __future__ import annotations

from collections import Counter

from .controls import Control
from .rules import plain
from .tasks import SAME_PLACE

Listed = tuple[Control, ...]

ROWS = frozenset({"row", "outline row", "list item", "listitem", "tree item", "treeitem"})
MENU_ITEMS = frozenset({"menu item", "menuitem"})
#: Every window has these, and nothing else has.
_OF_A_WINDOW = frozenset(
    {"close button", "minimize button", "zoom button", "full screen button", "title bar"}
)
#: A button that is there only while a dialog is open.
_OF_A_DIALOG = frozenset({"cancel"})
_MENU_BAR_ITEM = "menu bar item"
#: The menu bar is at the top of the screen, in thousandths of the picture.
MENU_BAR_HIGH = 40
#: So many controls have to move together before that counts as a view that moved.
ENOUGH = 3
#: Two controls that moved together may be apart by so much, because places are rounded.
ROUNDED = 2


def kind(one: Control) -> tuple[str, str]:
    """What tells a control from another one, besides its place."""
    return plain(one.label) or one.label.strip(), one.role


def came(before: Listed, after: Listed) -> Listed:
    """The controls of ``after`` that are more than ``before`` had of their name and kind.

    If there were some of that name before, the ones furthest from them count as new.
    """
    had = Counter(map(kind, before))
    new: list[Control] = []
    for name, count in (Counter(map(kind, after)) - had).items():
        old = [one for one in before if kind(one) == name]
        alike = sorted((one for one in after if kind(one) == name), key=lambda one: -_away(one, old))
        new += alike[:count]
    return tuple(new)


def _away(one: Control, others: list[Control]) -> int:
    return min((abs(one.x - other.x) + abs(one.y - other.y) for other in others), default=0)


def front_app(controls: Listed) -> str | None:
    """The app in front: its menu comes right after the one with the apple. ``None`` without a menu bar."""
    bar = [c for c in controls if c.role == _MENU_BAR_ITEM and c.y <= MENU_BAR_HIGH]
    names = [plain(one.label) for one in sorted(bar, key=lambda one: one.x)]
    return names[1] if len(names) > 1 and names[0] == "apple" and names[1] else None


def is_same_app(before: Listed, after: Listed) -> bool:
    """Whether the same app is in front. Without a menu bar, something has to be there still."""
    stayed = {kind(one) for one in before} & {kind(one) for one in after}
    return front_app(before) == front_app(after) and bool(stayed)


def rows(controls: Listed) -> Listed:
    """The rows and list items."""
    return tuple(one for one in controls if one.role in ROWS)


def on_line(one: Control, y: int) -> bool:
    """Whether a control is on the same line as this height."""
    return abs(one.y - y) <= SAME_PLACE


def opened_a_window(new: Listed) -> bool:
    """Whether the new controls belong to a window or a dialog."""
    return any(one.role in _OF_A_WINDOW or plain(one.label) in _OF_A_DIALOG for one in new)


def shift(before: Listed, after: Listed) -> tuple[int, int] | None:
    """How far the view has moved. ``None`` if it stands still, or if its controls did not move together.

    Only controls whose name nothing else has can be told apart. Those that stayed belong to a bar.
    """
    old, new = _single(before), _single(after)
    ways = [(new[k].x - old[k].x, new[k].y - old[k].y) for k in old.keys() & new.keys()]
    ways = [way for way in ways if max(map(abs, way)) > ROUNDED]
    if len(ways) < ENOUGH:
        return None
    first = ways[0]
    together = all(max(abs(x - first[0]), abs(y - first[1])) <= ROUNDED for x, y in ways)
    return first if together else None


def _single(controls: Listed) -> dict[tuple[str, str], Control]:
    often = Counter(map(kind, controls))
    return {kind(one): one for one in controls if one.label.strip() and often[kind(one)] == 1}
