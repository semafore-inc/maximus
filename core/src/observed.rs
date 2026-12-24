//! What the app read from the real control. This, not the server's description, decides the safety level.

use serde_json::{Value, json};

use crate::text;

/// The place a drag would end.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Place {
    /// There is a control there.
    pub found: bool,
    /// Its words.
    pub label: String,
    /// Its role, in plain lower-case words.
    pub role: String,
    /// It hides what is typed. `None` when the app did not say.
    pub secure: Option<bool>,
    /// The app that owns it.
    pub app: String,
    /// That app's bundle identifier, which does not change with the language.
    pub bundle: Option<String>,
    /// It belongs to Maximus itself.
    pub own: bool,
}

/// The control an action would reach.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Observed {
    /// The control itself.
    pub at: Place,
    /// Where a drag would end.
    pub to: Option<Place>,
    /// The window's title.
    pub window: Option<String>,
    /// The control is part of the browser itself, outside the page's content. Only the app can tell.
    pub browser_ui: bool,
    /// What the control holds now.
    pub value: Option<String>,
    /// What the action would affect, such as the recipient and the message, as read from the window. `None` when it
    /// could not be read. It is text from the screen: it is shown and covered by the digest, and never lowers a level.
    pub context: Option<Vec<(String, String)>>,
    /// The context exactly as the app sent it, so the digest notices a change in a list that could not be read.
    pub raw_context: Value,
    /// There was more to show than anyone could review.
    pub too_much_context: bool,
}

const MAX_CONTEXT_ENTRIES: usize = 200;
const MAX_CONTEXT_CHARS: usize = 200_000;

/// All of the context, or nothing. A list that is only partly readable must not look complete.
fn context(event: &Value) -> Option<Vec<(String, String)>> {
    let entries = event.get("context")?.as_array()?;
    entries.iter().map(|entry| Some((string(entry, "name")?, string(entry, "value")?))).collect()
}

fn is_too_much(context: &[(String, String)], value: &str) -> bool {
    let chars = context.iter().map(|(n, v)| n.chars().count().saturating_add(v.chars().count()));
    context.len() > MAX_CONTEXT_ENTRIES || chars.fold(value.chars().count(), usize::saturating_add) > MAX_CONTEXT_CHARS
}

fn string(value: &Value, name: &str) -> Option<String> {
    value.get(name).and_then(Value::as_str).map(str::to_owned)
}

impl Place {
    fn parse(value: &Value) -> Self {
        Self {
            found: value.get("found") == Some(&Value::Bool(true)),
            label: string(value, "label").unwrap_or_default(),
            role: text::normal_role(&string(value, "role").unwrap_or_default()),
            secure: value.get("secure").and_then(Value::as_bool),
            app: string(value, "app").unwrap_or_default(),
            bundle: string(value, "bundle").filter(|b| !b.is_empty()),
            // Anything but a clear "no" counts as our own.
            own: value.get("own").is_some_and(|v| v != &Value::Bool(false) && !v.is_null()),
        }
    }

    fn to_json(&self) -> Value {
        json!({
            "found": self.found, "label": self.label, "role": self.role, "secure": self.secure,
            "app": self.app, "bundle": self.bundle, "own": self.own,
        })
    }
}

impl Observed {
    /// Reads a `target_checked` event. Whatever is missing stays unknown, and unknown is never treated as safe.
    pub(crate) fn parse(event: &Value) -> Self {
        let (context, value) = (context(event), string(event, "value"));
        Self {
            at: Place::parse(event),
            to: event.get("to").filter(|v| v.is_object()).map(Place::parse),
            window: string(event, "window"),
            browser_ui: event.get("browser_ui") == Some(&Value::Bool(true)),
            too_much_context: is_too_much(context.as_deref().unwrap_or_default(), value.as_deref().unwrap_or_default()),
            value,
            context,
            raw_context: event.get("context").cloned().unwrap_or_default(),
        }
    }

    /// Everything an approval depends on. If any of it changes, the approval no longer fits.
    pub(crate) fn to_json(&self) -> Value {
        json!({
            "at": self.at.to_json(),
            "to": self.to.as_ref().map(Place::to_json),
            "window": self.window,
            "browser_ui": self.browser_ui,
            "value": self.value,
            "context": self.raw_context,
        })
    }
}
