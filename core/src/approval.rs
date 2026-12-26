//! Approvals. Each one is tied to a digest of the exact action and the exact control.

use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::action::{Action, Kind};
use crate::card::Card;
use crate::observed::{MAX_CONTEXT_CHARS, Observed, running_words};
use crate::text::{shortened, visible};

/// A question that is on the screen now.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct Approval {
    pub name: String,
    pub digest: String,
    pub summary: String,
    pub shown: String,
}

/// Covers the controls and what the card is about. Object keys are sorted, so the same content always gives the same digest.
pub(crate) fn digest(action: &Action, seen: &Observed) -> String {
    hashed(&json!({
        "purpose": "maximus.approval.v2", "action": action.to_json(), "controls": seen.controls(),
        "about": Card::new(action, seen, false).about,
    }))
}

/// For a line of the lasting memory.
pub(crate) fn digest_of_a_line(line: &str) -> String {
    hashed(&json!({"purpose": "maximus.keep.v1", "line": line}))
}

fn hashed(content: &Value) -> String {
    Sha256::digest(content.to_string().as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
}

/// Stands for what the person would say no to, without the warning that it may repeat something.
pub(crate) fn shown(action: &Action, seen: &Observed) -> String {
    let card = Card::new(action, seen, false);
    if card.is_certain {
        return hashed(&json!(["card", card.about]));
    }
    hashed(&json!([summary(action, seen), details(action, seen, false)]))
}

/// What an attempt would do, apart from its name and position. Used to notice a second attempt at the same thing.
pub(crate) fn likeness(action: &Action, seen: &Observed) -> String {
    let what = match &action.kind {
        Kind::Type { text, .. } => text.clone(),
        Kind::Key { chord } => chord.names().join("+"),
        Kind::OpenApp { app } => app.clone(),
        _ => String::new(),
    };
    let place = &seen.at;
    hashed(&json!([action.kind_name(), what, place.label, place.role, place.app, seen.window]))
}

fn named(label: &str) -> String {
    if label.trim().is_empty() {
        "a control without a name".to_owned()
    } else {
        // On one line, or a name could push the rest of the question away.
        format!("“{}”", shortened(&label.split_whitespace().collect::<Vec<_>>().join(" "), 80))
    }
}

/// The app that would open, or the name the server used when the app did not say.
fn real_name<'a>(asked_for: &'a str, seen: &'a Observed) -> &'a str {
    if seen.at.app.trim().is_empty() { asked_for } else { &seen.at.app }
}

pub(crate) fn summary(action: &Action, seen: &Observed) -> String {
    let place = &seen.at;
    let control = named(&place.label);
    let what = match &action.kind {
        Kind::Click { name: "double_click", .. } => format!("Double-click {control}"),
        Kind::Click { name: "right_click", .. } => format!("Right-click {control}"),
        Kind::Drag { .. } => {
            let end = seen.to.as_ref().filter(|to| to.found);
            format!(
                "Drag {control} to {}",
                end.map_or("a place that could not be read".to_owned(), |to| named(&to.label))
            )
        }
        Kind::Scroll { .. } => format!("Scroll {control}"),
        Kind::Type { .. } => format!("Type into {control}"),
        Kind::Key { chord } => format!("Press {} in {control}", chord.names().join("+")),
        Kind::OpenApp { app } => return format!("Open {}?", named(real_name(app, seen))),
        _ => format!("Click {control}"),
    };
    let app = if place.app.trim().is_empty() { "an unknown app".to_owned() } else { shortened(&place.app, 60) };
    format!("{what} in {app}?")
}

/// Everything the person is agreeing to, in full.
fn details(action: &Action, seen: &Observed, may_repeat: bool) -> Vec<Value> {
    let place = &seen.at;
    let row = |name: &str, value: &str| json!({"name": visible(name), "value": visible(value)});
    let mut rows = Vec::new();
    if may_repeat {
        rows.push(row("Careful", "This may already have happened. Look before you say yes."));
    }
    if let Kind::OpenApp { app } = &action.kind {
        rows.push(row("App", real_name(app, seen)));
        rows.push(row("Identifier", place.bundle.as_deref().unwrap_or("It has none")));
    } else {
        rows.extend([row("App", &place.app), row("Control", &place.label)]);
        rows.extend(place.names.iter().map(|name| row("Also called", name)));
    }
    if let Some(window) = &seen.window {
        rows.push(row("Window", window));
    }
    if let Kind::Type { text, .. } = &action.kind {
        rows.push(row("Text", text));
    }
    if let Some(to) = &seen.to {
        rows.push(row("Drop on", &format!("{} ({})", to.label, to.app)));
        rows.extend(to.names.iter().map(|name| row("Drop on, also called", name)));
    }
    if let Some(value) = seen.value.as_ref().filter(|v| !v.is_empty()) {
        rows.push(row("Contains", value));
    }
    match seen.context.as_deref() {
        None | Some([]) => rows.push(row("Not read", "What this would affect could not be read. Look at it first.")),
        Some(context) if seen.too_much_context => {
            rows.push(row("Not read", "Not all of this window is listed here. Look at it first."));
            rows.extend(fitted(context, seen.value.as_deref()).iter().map(|(name, value)| row(name, value)));
        }
        Some(_) if seen.incomplete => {
            rows.push(row("Not read", "Not all of this window could be read. Look at it first."));
            rows.extend(seen.context.iter().flatten().map(|(name, value)| row(name, value)));
        }
        Some(context) => rows.extend(context.iter().map(|(name, value)| row(name, value))),
    }
    rows
}

/// The fields, which are few enough for a question, and as many of the other words as there is room for.
fn fitted(context: &[(String, String)], value: Option<&str>) -> Vec<(String, String)> {
    let words = running_words(context);
    let is_field = |at: usize| Some(at) != words;
    let fields = context.iter().enumerate().filter(|(at, _)| is_field(*at)).map(|(_, row)| row.clone());
    let mut rows: Vec<_> = fields.collect();
    let used = rows.iter().map(|(name, value)| name.chars().count().saturating_add(value.chars().count()));
    let used = used.fold(value.map_or(0, |value| value.chars().count()), usize::saturating_add);
    if let Some((name, value)) = words.and_then(|at| context.get(at)) {
        rows.push((name.clone(), shortened(value, MAX_CONTEXT_CHARS.saturating_sub(used))));
    }
    rows
}

impl Approval {
    pub(crate) fn new(number: u64, action: &Action, seen: &Observed) -> Self {
        Self {
            name: format!("ap{number}"),
            digest: digest(action, seen),
            summary: summary(action, seen),
            shown: shown(action, seen),
        }
    }

    pub(crate) fn show(&self, action: &Action, seen: &Observed, may_repeat: bool, why: Option<&str>) -> Value {
        let mut effect = json!({
            "effect": "approval_show", "approval": self.name, "digest": self.digest, "summary": self.summary,
            "details": details(action, seen, may_repeat), "card": Card::new(action, seen, may_repeat).to_json(),
        });
        if let (Some(why), Some(fields)) = (why, effect.as_object_mut()) {
            fields.insert("not_as_requested".to_owned(), json!(why));
        }
        effect
    }
}
