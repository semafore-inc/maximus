"""Which steps may start while the person is still speaking.

At once, only those that should change nothing, going by the kind of step and the kind of control. What a
control is called makes no difference, so this holds in every language. A switch may start once its part of
the sentence is over (``clear.py``), because one more click takes it back. So may a plain button whose name
says that its counterpart undoes it, such as "Larger" or "Bold": every word of the name must be on a short
list of English words, and none on the list of words that send, buy, delete, submit, confirm or close.
Everything else waits for the end of the sentence, because its last words may change it: every other button,
every link, text and key, whatever it is for.

The model says what kind of control it is, and may be wrong. If the device sent a list of the controls in the
picture, what is there has to be harmless too. The device sorts the real one, by names like these
(``role_named`` in ``core/src/safety.rs``), and still holds or asks about a step that is more than it seemed.
"""

from __future__ import annotations

from .controls import Control
from .messages import Action
from .moved import may_hit
from .rules import CONTROL_WORDS, RISKY_VERBS, plain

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
TURNS_BACK = frozenset({"check box", "checkbox", "radio button", "radio", "switch", "toggle"})

#: A button of this kind, and nothing more special, may be a plain one.
_BUTTONS = frozenset({"button"})

#: Words on a button that changes how something looks or how much of it shows, and that a button beside it
#: changes back. A name counts only if all of its words are here. English only: any other name waits.
UNDONE = frozenset(
    {"larger", "smaller", "bigger", "bold", "italic", "underline", "zoom", "in", "out", "show", "hide"}
    | {"expand", "collapse", "more", "less", "details", "text", "font", "size", "increase", "decrease"}
    | {"red", "blue", "green", "yellow", "orange", "purple", "pink", "black", "white", "grey", "gray"}
    | {"light", "dark", "mute", "unmute", "left", "right", "center", "centre", "align", "sidebar"}
)

#: Words on a button that never starts from an unfinished sentence, whatever the model says of it. Nothing
#: here is asked of the model, and nothing on the list above may be here.
CONSEQUENTIAL = frozenset(
    RISKY_VERBS
    | frozenset().union(*CONTROL_WORDS.values())
    | {"apply", "done", "finish", "sign", "log", "login", "logout", "subscribe", "book", "transfer"}
    | {"reset", "clear", "replace", "overwrite", "move", "archive", "don't", "dont", "anyway", "all"}
)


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
    return _hits_only(action, controls, TURNS_BACK)


def is_plain_and_undone(action: Action, controls: tuple[Control, ...] | None = None) -> bool:
    """Whether a step is one click on a plain button that its counterpart undoes. In doubt, it is not.

    The name that the model wrote and every name that the list of its picture has there must say so, and none
    of them may hold a consequential word. Without a name, nobody knows.
    """
    if not _hits_only(action, controls, _BUTTONS) or action.target is None:
        return False
    labels = (action.target.label, *(one.label for one in may_hit(action, controls or ())))
    return all(map(_is_undone, labels))


def _is_undone(label: str) -> bool:
    """Whether every word of a name is one of ``UNDONE``, and none is consequential. The second rule wins."""
    words = frozenset(plain(label).split())
    return bool(words) and words <= UNDONE and not words & CONSEQUENTIAL


def _hits_only(action: Action, controls: tuple[Control, ...] | None, kinds: frozenset[str]) -> bool:
    """Whether a single click goes to a control of these kinds, also by the list of its picture."""
    if action.kind != "click" or action.target is None:
        return False
    roles = (action.target.role, *(one.role for one in may_hit(action, controls or ())))
    return all(role.replace("_", " ").lower() in kinds for role in roles)
