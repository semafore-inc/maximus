//! Where the core itself put the keyboard.
//!
//! An app often has another name for a field than the one that shows in it, so the name alone does not tell whether text
//! goes where it was meant to go. It does if the core's own last click on such a field put the keyboard there, or its own
//! shortcut.

use crate::action::{Action, Kind};
use crate::observed::Observed;
use crate::{safety, text};

#[derive(Clone, Debug, Default)]
pub(super) struct Keyboard {
    /// The field that was clicked or written into last, and what the server called it.
    field: Option<(String, Vec<String>)>,
    /// The last step was a shortcut: the request it was for, and the control that had the keyboard before it.
    before_shortcut: Option<(Option<u64>, Option<String>)>,
}

impl Keyboard {
    /// This step goes to the computer now.
    pub(super) fn follow(&mut self, action: &Action, seen: &Observed) {
        self.before_shortcut = match &action.kind {
            Kind::Key { chord } if chord.modifiers.iter().any(|held| matches!(*held, "cmd" | "ctrl")) => {
                Some((action.ask, seen.at.element.clone()))
            }
            _ => None,
        };
        let is_put_there = match &action.kind {
            Kind::Click { name, .. } => *name != "right_click",
            kind => matches!(kind, Kind::Type { .. }),
        };
        if is_put_there && safety::is_a_text_field(&seen.at) {
            self.field = known(seen).zip(said(action));
        }
    }

    /// Only the core's own steps count, and the person may have put the keyboard somewhere else.
    pub(super) fn person_acted(&mut self) {
        self.before_shortcut = None;
    }

    /// The field that has the keyboard is the one that the server means, whatever its app calls it.
    pub(super) fn is_where_meant(&self, action: &Action, seen: &Observed) -> bool {
        let Some(here) = known(seen) else { return false };
        let is_the_same =
            self.field.as_ref().is_some_and(|(field, name)| *field == here && said(action).as_ref() == Some(name));
        // A shortcut such as cmd+l or cmd+n goes to one certain place. One such as cmd+a leaves the keyboard where it is.
        let is_moved = self
            .before_shortcut
            .as_ref()
            .is_some_and(|(ask, before)| *ask == action.ask && before.as_ref() != Some(&here));
        is_the_same || is_moved
    }
}

fn known(seen: &Observed) -> Option<String> {
    seen.at.element.clone().filter(|element| !element.is_empty())
}

fn said(action: &Action) -> Option<Vec<String>> {
    action.target().map(|target| text::words(&target.label))
}
