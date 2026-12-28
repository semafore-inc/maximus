"""What the device may say of a control that it read right before and right after a step.

Only the device can know what a field holds or whether a switch is on, and the words themselves are nobody's
business. So it compares, and says how often, on or off, yes or no. No text from the screen is in here.

The Mac sends text occurrence counts and value-change flags for completed typing and key steps.
Other readings are optional. A result without them, or with something odd in them, counts as before.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

#: What a checkbox, a switch, a radio button, a tab or a row can be.
STATES = frozenset({"on", "off", "mixed"})


@dataclass(frozen=True)
class Reading:
    """What the device read. ``None`` stands for everything that it did not say."""

    #: How often the control with the keyboard held the typed text, before and after.
    text: tuple[int, int] | None = None
    state: tuple[str, str] | None = None  #: Of the control that was clicked, before and after.
    focus_moved: bool | None = None  #: Whether another control has the keyboard now.
    changed: bool | None = None  #: Whether the control that had the keyboard holds something else now.
    front: bool | None = None  #: Whether the app that was to be opened is in front.
    scrolled: bool | None = None  #: Whether the view under the point has moved.


def parse_reading(value: Any) -> Reading | None:
    """``now`` in ``maximus.result``. It is only a help, so what is odd in it is left out."""
    if not isinstance(value, Mapping):
        return None
    found = Reading(
        text=_pair(value.get("text"), _is_count),
        state=_pair(value.get("state"), _is_state),
        focus_moved=_flag(value.get("focus_moved")),
        changed=_flag(value.get("changed")),
        front=_flag(value.get("front")),
        scrolled=_flag(value.get("scrolled")),
    )
    return None if found == Reading() else found


def _pair(value: Any, fits: Callable[[Any], bool]) -> tuple[Any, Any] | None:
    whole = isinstance(value, list) and len(value) == 2 and all(map(fits, value))
    return (value[0], value[1]) if whole else None


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_state(value: Any) -> bool:
    return isinstance(value, str) and value in STATES


def _flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None
