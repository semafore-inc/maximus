//! Whether the keyboard is in the field that the server means.
//!
//! An app often has another name for a field than the one that shows in it, and some apps say nothing about their fields.
//! So a name that fits is one sign, and the core's own click or shortcut that put the keyboard there is another.

use super::own_text;
use crate::action::{Action, Kind};
use crate::observed::Observed;
use crate::{safety, text};
use serde_json::Value;

/// The app has a new picture only if something has changed. If none came for so long, the text shows nowhere, and the
/// server goes on with the picture it has.
const PICTURE_WAIT_MS: u64 = 3_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Aim {
    Meant,
    /// It says nothing about itself, or another name than the field that was clicked for this.
    Unknown,
    /// It is called something else, and nothing says that it is the one all the same.
    Another,
}

#[derive(Clone, Debug)]
struct Clicked {
    ask: Option<u64>,
    /// What the server called the control.
    said: Vec<String>,
    app: String,
    /// The app's own name of it, if it is a field for text. A field with another name is then another one.
    field: Option<Vec<String>>,
    /// The control that had the keyboard at the next step. A key may move it on from there.
    then: Option<String>,
}

/// Only a later picture can show where that text is.
#[derive(Clone, Copy, Debug)]
struct Doubt {
    /// The last picture before the text was there, if one is known.
    frame: Option<u64>,
    ended: u64,
}

#[derive(Clone, Debug, Default)]
pub(super) struct Keyboard {
    /// The server of this connection knows what `field_unknown` means.
    is_understood: bool,
    /// The field that was clicked or written into last, and what the server called it.
    field: Option<(String, Vec<String>)>,
    clicked: Option<Clicked>,
    /// Text went to a place that may not be the field that was meant.
    doubt: Option<Doubt>,
    /// The last step was a shortcut: the request it was for, and the control that had the keyboard before it.
    before_shortcut: Option<(Option<u64>, Option<String>)>,
}

impl Keyboard {
    /// The server says in `maximus.ready` what it knows.
    pub(super) fn meet(&mut self, message: &Value) {
        self.is_understood = message.get("field_unknown") == Some(&Value::Bool(true));
    }

    pub(super) fn disconnect(&mut self) {
        (self.is_understood, self.doubt) = (false, None);
    }

    pub(super) fn is_understood(&self) -> bool {
        self.is_understood
    }

    /// This step goes to the computer now.
    pub(super) fn follow(&mut self, action: &Action, seen: &Observed) {
        let is_sure = self.aim(action, seen) == Aim::Meant;
        self.before_shortcut = match &action.kind {
            Kind::Key { chord } if chord.modifiers.iter().any(|held| matches!(*held, "cmd" | "ctrl")) => {
                Some((action.ask, seen.at.element.clone()))
            }
            _ => None,
        };
        let is_put_there = match &action.kind {
            Kind::Click { name, .. } => *name != "right_click",
            Kind::Type { .. } => is_sure,
            _ => false,
        };
        if is_put_there && safety::is_a_text_field(&seen.at) {
            self.field = known(seen).zip(said(action));
        }
        match &action.kind {
            Kind::Click { .. } => {
                self.clicked = said(action).map(|said| Clicked {
                    ask: action.ask,
                    said,
                    app: own_text::app(&seen.at),
                    field: safety::is_a_text_field(&seen.at).then(|| named(seen)).filter(|name| !name.is_empty()),
                    then: None,
                });
            }
            Kind::Key { .. } | Kind::Type { .. } => {
                if let Some(clicked) = self.clicked.as_mut().filter(|clicked| clicked.then.is_none()) {
                    clicked.then = known(seen);
                }
            }
            _ => {}
        }
    }

    /// Only the core's own steps count, and the person may have put the keyboard somewhere else.
    pub(super) fn person_acted(&mut self) {
        (self.clicked, self.before_shortcut) = (None, None);
    }

    /// Text for a field that nobody can tell has been typed.
    pub(super) fn has_doubt(&mut self, frame: Option<u64>, ended: u64) {
        self.doubt = Some(Doubt { frame, ended });
    }

    /// A key that was planned before anybody could see where that text went. Return could send it to the wrong place.
    pub(super) fn is_too_early(&self, action: &Action, came: u64) -> bool {
        let is_before = |doubt: Doubt| match doubt.frame {
            Some(frame) => action.frame <= frame && came < doubt.ended.saturating_add(PICTURE_WAIT_MS),
            None => came <= doubt.ended,
        };
        matches!(action.kind, Kind::Key { .. }) && self.doubt.is_some_and(is_before)
    }

    /// Of text, whose control takes it. Anything else does not depend on this.
    pub(super) fn aim(&self, action: &Action, seen: &Observed) -> Aim {
        if !matches!(action.kind, Kind::Type { .. }) || said(action).is_none_or(|said| said.is_empty()) {
            return Aim::Meant;
        }
        if safety::is_called_that(action, &seen.at) || self.is_put_there(action, seen) {
            return Aim::Meant;
        }
        if !safety::is_a_text_field(&seen.at) {
            // The keys of a calculator are meant as they are.
            return if safety::means_a_field(action) { Aim::Unknown } else { Aim::Meant };
        }
        if !safety::has_a_name(&seen.at) || self.is_clicked_for(action, seen) { Aim::Unknown } else { Aim::Another }
    }

    /// The core's own step put the keyboard into this very field, so its name does not matter.
    fn is_put_there(&self, action: &Action, seen: &Observed) -> bool {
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

    /// The last click was for a control that the server calls the same. An app may tell of one control under a click, and
    /// of another one in it that has the keyboard.
    fn is_clicked_for(&self, action: &Action, seen: &Observed) -> bool {
        self.clicked.as_ref().is_some_and(|clicked| {
            let stays = clicked.then.is_none() || clicked.then == known(seen);
            stays
                && clicked.field.as_ref().is_none_or(|name| *name == named(seen))
                && clicked.ask == action.ask
                && Some(&clicked.said) == said(action).as_ref()
                && clicked.app == own_text::app(&seen.at)
        })
    }
}

fn known(seen: &Observed) -> Option<String> {
    seen.at.element.clone().filter(|element| !element.is_empty())
}

fn named(seen: &Observed) -> Vec<String> {
    text::words(&seen.at.label)
}

fn said(action: &Action) -> Option<Vec<String>> {
    action.target().map(|target| text::words(&target.label))
}
