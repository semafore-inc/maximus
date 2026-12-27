"""Writes down why the device turned a step back. Nothing from the screen or the person goes to the log."""

from __future__ import annotations

import logging

from .messages import Result, Target
from .tasks import Step

log = logging.getLogger("maximus.steps")

#: The roles that the device knows, and a few that models write. A model could also write a name there.
ROLES = frozenset(
    {
        *(
            "field",
            "input",
            "text field",
            "textfield",
            "textbox",
            "text box",
            "text input",
            "combo box",
            "combobox",
        ),
        *(
            "text area",
            "textarea",
            "text view",
            "search field",
            "searchbox",
            "search box",
            "secure text field",
        ),
        *(
            "button",
            "menu item",
            "menuitem",
            "check box",
            "checkbox",
            "radio button",
            "radio",
            "switch",
            "toggle",
        ),
        *("group", "image", "icon", "color well", "row", "static text", "text", "label", "tab", "tab button"),
        *("heading", "list item", "listitem", "outline row", "tree item", "treeitem", "dock item", "link"),
        *(
            "cell",
            "gridcell",
            "table cell",
            "pop up button",
            "popup button",
            "menu button",
            "menu bar item",
            "menu",
        ),
        *(
            "disclosure triangle",
            "slider",
            "stepper",
            "incrementor",
            "scroll bar",
            "splitter",
            "value indicator",
        ),
        *(
            "date time area",
            "close button",
            "minimize button",
            "zoom button",
            "full screen button",
            "title bar",
        ),
        *(
            "web area",
            "scroll area",
            "window",
            "list",
            "table",
            "outline",
            "canvas",
            "layout area",
            "layout item",
        ),
        *("browser", "grid", "toolbar", "tab group", "split group", "control"),
    }
)


def _role(target: Target | None) -> str:
    if target is None:
        return "nothing"
    role = target.role.strip().lower()
    return role if role in ROLES else "another role"


def note_turned_back(step: Step, result: Result) -> None:
    """One line for a step whose control was another one than was meant."""
    if result.status != "stale" or result.reason != "target_changed":
        return
    there = result.target
    named = "unknown" if there is None else "yes" if there.label.strip() else "no"
    log.info(
        "%s was turned back: %s, meant: %s, there: %s, has a name: %s, check: %s",
        step.short,
        step.action.kind,
        _role(step.action.target),
        _role(there),
        named,
        result.check or "unknown",
    )
