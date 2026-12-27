//! What may run while the person is still saying the sentence that it comes from. It changes nothing, so a correction in
//! the same sentence comes in time for everything that does.

use crate::action::{Action, Kind};
use crate::observed::Place;

/// A click there puts the caret into a field, selects something, or opens a list of choices. Not a link, since a page can
/// tie anything to it, nor a label, which can switch the box beside it.
///
/// `contract/moves_around.json` has the same list, and so does the server for what the model says. Tests compare them.
pub const MOVES_AROUND: [&str; 30] = [
    "text field",
    "textfield",
    "textbox",
    "text box",
    "text input",
    "combo box",
    "combobox",
    "text area",
    "textarea",
    "text view",
    "search field",
    "searchbox",
    "search box",
    "field",
    "row",
    "outline row",
    "list item",
    "listitem",
    "tree item",
    "treeitem",
    "tab",
    "tab button",
    "cell",
    "gridcell",
    "table cell",
    "pop up button",
    "popup button",
    "menu button",
    "menu bar item",
    "disclosure triangle",
];

/// Goes by the control that is really there. No key counts, because it goes to whatever has the focus.
pub(crate) fn only_moves_around(action: &Action, real: &Place) -> bool {
    match &action.kind {
        Kind::Draw { .. } | Kind::Clear { .. } | Kind::Scroll { .. } | Kind::OpenApp { .. } => true,
        Kind::Click { name, .. } => *name == "click" && MOVES_AROUND.contains(&real.role.as_str()),
        Kind::Drag { .. } | Kind::Type { .. } | Kind::Key { .. } => false,
    }
}
