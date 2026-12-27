"""Which steps may start while the person is still speaking.

At once, only those that should change nothing, going by the kind of step and the kind of control. What a
control is called makes no difference, so this holds in every language. A switch may start once its part of
the sentence is over (``clear.py``), because one more click takes it back. Everything else waits for the end
of the sentence, because its last words may change it: every button, link, text and key, whatever it is for.

The model says what kind of control it is, and may be wrong. If the device sent a list of the controls in the
picture, what is there has to be harmless too. The device sorts the real one, by names like these
(``role_named`` in ``core/src/safety.rs``), and still holds or asks about a step that is more than it seemed.
"""

from __future__ import annotations

from .controls import Control
from .messages import Action
from .moved import may_hit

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

#: A click there turns one thing on or off, and the same click, or one on its neighbour, turns it back. The
#: core has the same names (``press_is_serious`` in ``core/src/safety.rs``) and never lets one run from an
#: unfinished sentence if its name says that it agrees to something.
_TURNS_BACK = frozenset({"check box", "checkbox", "radio button", "radio", "switch", "toggle"})


def only_moves_around(action: Action, controls: tuple[Control, ...] | None = None) -> bool:
    """Whether a step should change nothing. In doubt, it does not count as one.

    No key does: it goes to whatever has the focus, and an arrow key there may move a slider. ``controls`` are
    those of its picture, if they are known.
    """
    if action.draws or action.kind in ("scroll", "open_app"):
        return True
    return _hits_only(action, controls, _MOVES_AROUND)


def is_taken_back_at_once(action: Action, controls: tuple[Control, ...] | None = None) -> bool:
    """Whether a step only turns a switch, a box or one of some choices. In doubt, it does not.

    A plain button is in doubt, always: nobody here knows whether it sends, buys or deletes.
    """
    return _hits_only(action, controls, _TURNS_BACK)


def _hits_only(action: Action, controls: tuple[Control, ...] | None, kinds: frozenset[str]) -> bool:
    """Whether a single click goes to a control of these kinds, also by the list of its picture."""
    if action.kind != "click" or action.target is None:
        return False
    roles = (action.target.role, *(one.role for one in may_hit(action, controls or ())))
    return all(role.replace("_", " ").lower() in kinds for role in roles)
