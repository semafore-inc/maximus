//! What the server took from the person's own words, before any step.
//!
//! One can also be for a line of the lasting memory. That one never lets a step run.
//!
//! A permit names one message or one deletion. It lets a single step run without a question, and only if the real window
//! carries exactly the name in it, and exactly its text goes out. Nothing here interprets a name. So it covers only keys and
//! text for a control that shows what they do: Return in the field with the message, or Delete on what is chosen. What a
//! button does is only in its name, and that is for a judgement.

use serde_json::Value;

use crate::action::{Action, Kind};
use crate::intent::{Decision, Effect, Facts, beyond_judgement, normal, title};
use crate::observed::Observed;
use crate::{safety, text};

/// Something the person asked for.
#[derive(Clone, Debug, PartialEq)]
pub struct Permit {
    /// The request whose words it was taken from. 0 if the server did not say.
    pub from: u64,
    /// What was asked for.
    pub what: Wish,
}

/// What a permit covers.
#[derive(Clone, Debug, PartialEq)]
pub enum Wish {
    /// This text goes to this person or group. Without a text, there is nothing to compare.
    Send {
        /// The whole name.
        to: String,
        /// The whole message.
        text: Option<String>,
    },
    /// This is deleted.
    Delete {
        /// Its whole name.
        what: String,
    },
    /// This is remembered for good. It is no step.
    Keep {
        /// The whole line.
        text: String,
    },
}

const LONGEST_NAME: usize = 200;
const LONGEST_TEXT: usize = 5_000;

impl Permit {
    /// Nothing for any other effect, because that needs a yes in any case.
    pub(crate) fn parse(given: &Value) -> Option<Self> {
        let part = |name: &str, max: usize| {
            let value = given.get(name)?.as_str()?;
            (value.chars().count() <= max).then(|| normal(value)).filter(|value| !value.is_empty())
        };
        let what = match given.get("effect")?.as_str()? {
            "send" => {
                let text = part("text", LONGEST_TEXT);
                // One that cannot be read is not the same as none.
                let is_readable = text.is_some() || given.get("text").is_none_or(Value::is_null);
                is_readable.then_some(Wish::Send { to: part("to", LONGEST_NAME)?, text })?
            }
            "delete" => Wish::Delete { what: part("what", LONGEST_NAME)? },
            "keep" => Wish::Keep { text: part("text", LONGEST_NAME)? },
            _ => return None,
        };
        Some(Self { from: given.get("from").and_then(Value::as_u64).unwrap_or_default(), what })
    }

    /// The words that the person typed have this name in them. For spoken ones, the core cannot know.
    pub(crate) fn is_named_in(&self, typed: &[String]) -> bool {
        let name = text::words(self.name());
        !name.is_empty() && typed.windows(name.len()).any(|part| part == name)
    }

    /// Whom or what it is for.
    pub(crate) fn name(&self) -> &str {
        let (Wish::Send { to: name, .. } | Wish::Delete { what: name } | Wish::Keep { text: name }) = &self.what;
        name
    }

    /// What a step with it does. Nothing if it is for no step.
    pub(crate) fn effect(&self) -> Option<Effect> {
        match self.what {
            Wish::Send { .. } => Some(Effect::Send),
            Wish::Delete { .. } => Some(Effect::Delete),
            Wish::Keep { .. } => None,
        }
    }

    /// The person asked to have just this line remembered.
    pub(crate) fn keeps(&self, line: &str) -> bool {
        matches!(&self.what, Wish::Keep { text } if *text == normal(line))
    }

    /// The step does just this, going by what is really there.
    pub(crate) fn covers(&self, action: &Action, seen: &Observed) -> bool {
        let there = Facts::read(action, seen);
        match &self.what {
            Wish::Send { to, text: Some(text) } => {
                let is_name = |own: &String| normal(own) == *to;
                let is_field = std::iter::once(&seen.at.label).chain(&seen.at.names).any(is_name);
                let is_window = title(to).is_some_and(|name| there.window.as_ref() == Some(&name));
                (is_field || is_window)
                    && there.files.as_ref().is_some_and(Vec::is_empty)
                    && sends(text, action, seen, &there)
            }
            Wish::Send { text: None, .. } | Wish::Keep { .. } => false,
            Wish::Delete { what } => {
                matches!(&action.kind, Kind::Key { chord } if chord.is(&[], "delete") || chord.is(&["cmd"], "delete"))
                    && there.selected.as_ref().is_some_and(|chosen| chosen == &[what.as_str()])
            }
        }
    }
}

/// The step sends this text from a text field, and there is no other text.
fn sends(wanted: &str, action: &Action, seen: &Observed, there: &Facts) -> bool {
    let Some(fields) = &there.fields else { return false };
    let holds = |text: &str| seen.value.as_deref().is_some_and(|value| normal(value) == text);
    safety::is_a_text_field(&seen.at)
        && match &action.kind {
            Kind::Key { chord } => {
                chord.is(&[], "return") && holds(wanted) && matches!(fields.as_slice(), [(_, value)] if value == wanted)
            }
            Kind::Type { text, .. } => {
                // Every line of it would be a message of its own.
                let is_one = text.ends_with(text::is_line_break) && !text.trim().contains(text::is_line_break);
                is_one && normal(text) == wanted && holds("") && fields.is_empty()
            }
            _ => false,
        }
}

/// What follows from the effect that the step itself names, and from the permit that it uses. The effect can only make the
/// step stricter.
pub(crate) fn decide(effect: Effect, permit: Option<&Permit>, action: &Action, seen: &Observed) -> Decision {
    if effect == Effect::None {
        return Decision::AsBefore;
    }
    if let Some(decision) = beyond_judgement(effect, action, seen) {
        return decision;
    }
    if permit.is_some_and(|permit| permit.effect() == Some(effect) && permit.covers(action, seen))
        && !safety::asks_by_fact(action, seen)
    {
        Decision::WasAskedFor
    } else {
        Decision::AsBeforeAtLeastSerious
    }
}
