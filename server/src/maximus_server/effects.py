"""What a step is expected to change, and how much is known about whether it did.

Every step is in one of five states: issued, executed, confirmed, uncertain, or it did nothing. What it is
expected to change follows from its kind and the kind of its control: a click on "Add row" brings one more of
something, Tab moves the keyboard, a text ends up in a field, a click on a menu opens it, and a row or a link
leads to another view. Nothing here looks at a picture. ``holding.py`` does, and decides with the answer
whether one more of the same step may go out: one that would do it twice waits while nobody knows what the
first one did.

The names of buttons are English, as in ``rules.py``. A name in another language is a plain change, which
does not double, so nothing is held for want of a word here. What must never run twice is decided by the
core and by ``serious.py``, not by these words.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from .controls import Control
from .harmless import TURNS_BACK
from .messages import Action, Target
from .moved import may_hit
from .rules import plain
from .tasks import TABS, may_have_sent, moves_on, only_selects
from .trying import FIELDS


class Seen(StrEnum):
    """How much is known about a step."""

    ISSUED = "issued"  #: It was sent, and the device has not said how it ended.
    EXECUTED = "executed"  #: The device ran it, and the program has not had its time to show it.
    CONFIRMED = "confirmed"  #: A picture or the check shows what it did.
    UNCERTAIN = "uncertain"  #: It ran or may have run, had its time, and nothing proves what it did.
    NOTHING = "nothing"  #: It did not run, or the check says that it changed nothing.


class Expects(StrEnum):
    """What shows if a step worked. The text is for the model."""

    COUNT = "one more of something is there"
    SWITCH = "its control shows the other state"
    TEXT = "the field holds the text"
    FOCUS = "the keyboard is somewhere else"
    OPENS = "a menu or a list of choices is there"
    VIEW = "another page, view or window is there"
    MOVES = "the view or the selection has moved"
    SENDS = "it is out, and may show nowhere"
    KEY = "what has the keyboard took the key"
    HIDDEN = "nothing need show"
    CHANGE = "something at its place looks different"
    NOTHING = "nothing changes"


#: One more of these does it twice: two rows, a switch that is off again, a text or a message twice.
DOUBLES = frozenset({Expects.COUNT, Expects.SWITCH, Expects.TEXT, Expects.KEY, Expects.SENDS})

_UNKNOWN = frozenset({Seen.ISSUED, Seen.EXECUTED, Seen.UNCERTAIN})
#: The device says so only of a step that did nothing.
_DID_NOTHING = frozenset({"cancelled", "stale", "refused", "denied", "failed"})

#: A click there opens a menu or a list of choices.
OPENERS = frozenset({"pop up button", "popup button", "menu button", "menu bar item", "disclosure triangle"})
_LEADS_ON = frozenset(
    {"row", "outline row", "list item", "listitem", "tree item", "treeitem", "tab", "tab button", "link"}
    | {"cell", "gridcell", "table cell", "menu item", "menuitem", "dock item"}
)
#: Words on a button that brings one more of something.
ADDS = frozenset({"add", "new", "insert", "duplicate", "create", "plus"})


@dataclass(frozen=True)
class Effect:
    """What one step is expected to change, and how much is known about it."""

    expects: Expects
    state: Seen

    @property
    def doubles(self) -> bool:
        """Whether one more of this step would do it twice."""
        return self.expects in DOUBLES

    @property
    def is_settled(self) -> bool:
        """Whether somebody knows what it did, or that it did nothing."""
        return self.state not in _UNKNOWN

    @property
    def must_wait(self) -> bool:
        """Whether the same step has to wait for more to be seen, and must not go out once more now."""
        return self.doubles and not self.is_settled


def seen(
    status: str, verdict: str | None, *, has_time: bool, clear: bool, serious: bool | None = None
) -> Seen:
    """The state of a step, from how the device said it ended, what the check said, and what a picture shows.

    ``has_time``: the program may still show it. ``clear``: a picture shows a change that is the step's own.
    """
    if status == "sent":
        return Seen.ISSUED
    if status == "failed" and serious:
        return Seen.UNCERTAIN  # it broke off late, and may be out all the same
    if status in _DID_NOTHING or verdict == "no":
        return Seen.NOTHING
    if verdict == "yes" or (status == "done" and clear):
        return Seen.CONFIRMED
    return Seen.EXECUTED if status == "done" and has_time else Seen.UNCERTAIN


def expected(
    action: Action, controls: tuple[Control, ...] | None = None, *, serious: bool | None = None
) -> Expects:
    """What shows if this step worked. ``controls``: those of its picture. ``serious``: the core's word."""
    if action.draws:
        return Expects.NOTHING
    if serious or (serious is None and _may_send(action, controls)):
        return Expects.SENDS
    if action.keys is not None:
        return _of_a_key(action)
    match action.kind:
        case "type":
            return Expects.TEXT
        case "scroll":
            return Expects.MOVES
        case "open_app" | "double_click":
            return Expects.VIEW
        case "right_click":
            return Expects.OPENS
        case "click":
            return _of_a_click(action, controls)
    return Expects.CHANGE


def _may_send(action: Action, controls: tuple[Control, ...] | None) -> bool:
    """Whether the name of the step, or of what is really there, says that it sends, pays or deletes."""
    if action.keys is not None:
        return action.keys[-1] == "enter"  # it presses whatever has the keyboard
    if action.kind != "click" or action.target is None:
        return False
    real = (replace(action, target=Target(one.label, one.role)) for one in may_hit(action, controls or ()))
    return may_have_sent(action, ()) or any(may_have_sent(one, ()) for one in real)


def _of_a_key(action: Action) -> Expects:
    keys = action.keys or ("",)
    if keys in TABS:
        return Expects.FOCUS
    if moves_on(action):
        return Expects.MOVES
    return Expects.HIDDEN if only_selects(action) else Expects.KEY


def _of_a_click(action: Action, controls: tuple[Control, ...] | None) -> Expects:
    """By the kind of the control: the one that the list of the picture has there, or the model's word."""
    there = may_hit(action, controls or ())
    target = action.target
    roles = [one.role for one in there] or ([target.role] if target is not None else [])
    kinds = {role.replace("_", " ").lower() for role in roles}
    labels = [one.label for one in there] or ([target.label] if target is not None else [])
    if kinds and kinds <= TURNS_BACK:
        return Expects.SWITCH
    if kinds and kinds <= FIELDS:
        return Expects.FOCUS
    if kinds and kinds <= OPENERS:
        return Expects.OPENS
    if kinds and kinds <= _LEADS_ON:
        return Expects.VIEW
    return Expects.COUNT if any(map(_adds, labels)) else Expects.CHANGE


def _adds(label: str) -> bool:
    return label.strip() == "+" or bool(ADDS & set(plain(label).split()))
