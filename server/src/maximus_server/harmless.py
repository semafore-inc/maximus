"""Which steps may start while the person is still speaking.

Only those that should change nothing, going by the kind of step and the kind of control. What a control is
called makes no difference, so this holds in every language. Everything else waits for the end of the
sentence, because its last words may change it.

The kind of control is what the model says it is. The device sorts the real one, by names like these
(``role_named`` in ``core/src/safety.rs``), and still holds or asks about a step that is more than it seemed.
"""

from __future__ import annotations

from .messages import Action

#: A click there puts the caret into a field, selects something, or opens a list of choices.
#: Not a link, since a page can tie anything to it, nor a label, which can switch the box beside it. "Text" is
#: missing because models write it for whatever they are not sure of.
_MOVES_AROUND = frozenset(
    {"text field", "textfield", "textbox", "text box", "text input", "combo box", "combobox"}
    | {"text area", "textarea", "text view", "search field", "searchbox", "search box", "field"}
    | {"row", "outline row", "list item", "listitem", "tree item", "treeitem", "tab", "tab button"}
    | {"cell", "gridcell", "table cell"}
    | {"pop up button", "popup button", "menu button", "menu bar item", "disclosure triangle"}
)


def only_moves_around(action: Action) -> bool:
    """Whether a step should change nothing. In doubt, it does not count as one.

    No key does: it goes to whatever has the focus, and an arrow key there may move a slider.
    """
    if action.draws or action.kind in ("scroll", "open_app"):
        return True
    if action.kind != "click" or action.target is None:
        return False
    return action.target.role.replace("_", " ").lower() in _MOVES_AROUND
