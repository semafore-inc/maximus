//! What the app read from the real control. This, not the server's description, decides the safety level.

use serde_json::{Value, json};

use crate::text;

/// The place a drag would end.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Place {
    /// There is a control there.
    pub found: bool,
    /// Tells it apart from another control that looks the same. Empty when nothing was found that a yes could be for,
    /// and `None` when the app broke the rules for it. Never shown or sent.
    pub element: Option<String>,
    /// The name that an approval shows.
    pub label: String,
    /// Its other names, such as a description, a placeholder or a help text. None of them is blank.
    pub names: Vec<String>,
    /// The app sent other names that could not be read, so one of them may say something serious.
    pub has_unread_names: bool,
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
    /// The same without the running words of the window.
    pub too_much_to_review: bool,
    /// The app could not read the window to its end.
    pub incomplete: bool,
    /// What is right around the control. `None` if that part was not read to its end. It helps to find text that waits there
    /// or was on a card, and is never shown or sent.
    pub around: Option<Vec<(String, String)>>,
    /// The text fields that go with the control, such as the recipient and the message. `None` if the app did not say.
    pub fields: Option<Vec<(String, String)>>,
    /// The names of what is chosen, for a step that is done to it. `None` if the app did not say.
    pub selected: Option<Vec<String>>,
    /// The names of the files that go out with the step. `None` if the app did not say.
    pub files: Option<Vec<String>>,
    /// The control, or what is chosen, is a file that the computer would run or install. `None` if the app did not say.
    pub program: Option<bool>,
    /// The bundle identifier of the app in front. `None` if that is not known, or if it is Maximus.
    pub front: Option<String>,
}

const MAX_ELEMENT: usize = 64;
const MAX_NAMES: usize = 50;
const MAX_CONTEXT_ENTRIES: usize = 200;
pub(crate) const MAX_CONTEXT_CHARS: usize = 200_000;

/// All of the context, or nothing. A list that is only partly readable must not look complete.
fn details(event: &Value, name: &str) -> Option<Vec<(String, String)>> {
    let entries = event.get(name)?.as_array()?;
    entries.iter().map(|entry| Some((string(entry, "name")?, string(entry, "value")?))).collect()
}

/// All of the names, or nothing.
fn names(event: &Value, list: &str) -> Option<Vec<String>> {
    event.get(list)?.as_array()?.iter().map(|name| name.as_str().map(str::to_owned)).collect()
}

/// Where all words of the window that are in no field stand, such as the history of a chat. The app sends them as one entry
/// after the fields. A field without a name is called the same, but comes before it.
pub(crate) fn running_words(context: &[(String, String)]) -> Option<usize> {
    context.iter().rposition(|(name, _)| name == "Text")
}

fn is_too_much(context: &[(String, String)], value: &str) -> bool {
    let chars = context.iter().map(|(n, v)| n.chars().count().saturating_add(v.chars().count()));
    context.len() > MAX_CONTEXT_ENTRIES || chars.fold(value.chars().count(), usize::saturating_add) > MAX_CONTEXT_CHARS
}

fn string(value: &Value, name: &str) -> Option<String> {
    value.get(name).and_then(Value::as_str).map(str::to_owned)
}

/// Anything but a clear "no", for a field that makes the rules stricter.
fn may_be_true(value: &Value, name: &str) -> bool {
    value.get(name).is_some_and(|v| v != &Value::Bool(false) && !v.is_null())
}

/// The other names of a control, and whether some of them could not be read.
fn other_names(value: &Value) -> (Vec<String>, bool) {
    let Some(given) = value.get("names").filter(|v| !v.is_null()) else { return (Vec::new(), false) };
    let all = given.as_array().map(Vec::as_slice).unwrap_or_default();
    let names: Vec<String> = all.iter().take(MAX_NAMES).filter_map(Value::as_str).map(str::to_owned).collect();
    let is_whole = given.is_array() && names.len() == all.len();
    (names, !is_whole)
}

impl Place {
    fn parse(value: &Value) -> Self {
        let found = value.get("found") == Some(&Value::Bool(true));
        let (names, has_unread_names) = other_names(value);
        let label = string(value, "label").unwrap_or_default();
        let mut names = names.into_iter().filter(|name| !name.trim().is_empty());
        // The first of the others stands in for a missing one.
        let label = if label.trim().is_empty() { names.next().unwrap_or(label) } else { label };
        Self {
            found,
            element: string(value, "element").filter(|e| e.chars().count() <= MAX_ELEMENT && !(found && e.is_empty())),
            label,
            names: names.collect(),
            has_unread_names,
            role: text::normal_role(&string(value, "role").unwrap_or_default()),
            secure: value.get("secure").and_then(Value::as_bool),
            app: string(value, "app").unwrap_or_default(),
            bundle: string(value, "bundle").filter(|b| !b.is_empty()),
            own: may_be_true(value, "own"),
        }
    }

    fn to_json(&self) -> Value {
        json!({
            "found": self.found, "element": self.element, "label": self.label, "names": self.names,
            "has_unread_names": self.has_unread_names, "role": self.role, "secure": self.secure, "app": self.app,
            "bundle": self.bundle, "own": self.own,
        })
    }

    /// Whether this holds for any of its names.
    pub(crate) fn any_name(&self, is_so: impl Fn(&str) -> bool) -> bool {
        is_so(&self.label) || self.names.iter().any(|name| is_so(name))
    }
}

impl Observed {
    /// Reads a `target_checked` event. Whatever is missing stays unknown, and unknown is never treated as safe.
    pub(crate) fn parse(event: &Value) -> Self {
        let (context, value) = (details(event, "context"), string(event, "value"));
        let (listed, held) = (context.as_deref().unwrap_or_default(), value.as_deref().unwrap_or_default());
        let mut fields = listed.to_vec();
        if let Some(at) = running_words(listed) {
            fields.remove(at);
        }
        Self {
            at: Place::parse(event),
            to: event.get("to").filter(|v| v.is_object()).map(Place::parse),
            window: string(event, "window"),
            browser_ui: event.get("browser_ui") == Some(&Value::Bool(true)),
            too_much_context: is_too_much(listed, held),
            too_much_to_review: is_too_much(&fields, held),
            value,
            context,
            raw_context: event.get("context").cloned().unwrap_or_default(),
            incomplete: may_be_true(event, "incomplete"),
            around: details(event, "around").filter(|around| !is_too_much(around, "")),
            fields: details(event, "fields"),
            selected: names(event, "selected"),
            files: names(event, "files"),
            program: event.get("program").filter(|v| !v.is_null()).map(|v| v != &Value::Bool(false)),
            front: string(event, "front").filter(|b| !b.is_empty()),
        }
    }

    /// The control belongs to the app in front, and that is not the one that was in front in the picture.
    pub(crate) fn is_in_another_app_than(&self, pictured: &str) -> bool {
        let is_front = |bundle: &str| self.front.as_deref().is_some_and(|front| front.eq_ignore_ascii_case(bundle));
        self.front.is_some() && !is_front(pictured) && self.at.bundle.as_deref().is_some_and(is_front)
    }

    /// The control itself, and where a drag ends.
    pub(crate) fn controls(&self) -> Value {
        json!([self.at.to_json(), self.to.as_ref().map(Place::to_json), self.browser_ui])
    }

    /// All that was read, for a step of which nobody knows what it is about. The app in front is left out,
    /// because a click on the approval may change it. What is around the control counts by what the card says of it.
    pub(crate) fn to_json(&self) -> Value {
        json!({
            "at": self.at.to_json(),
            "to": self.to.as_ref().map(Place::to_json),
            "window": self.window,
            "browser_ui": self.browser_ui,
            "value": self.value,
            "context": self.raw_context,
            "incomplete": self.incomplete,
            "fields": self.fields,
            "selected": self.selected,
            "files": self.files,
            "program": self.program,
        })
    }

    /// The app must say which control it read, whatever the action is.
    pub(crate) fn has_bad_element(&self) -> bool {
        self.at.element.is_none() || self.to.as_ref().is_some_and(|to| to.element.is_none())
    }

    /// Why nobody could say yes to this, so that it is left to the person.
    pub(crate) fn reason_not_to_ask(&self, is_drag: bool) -> Option<&'static str> {
        let is_known = |place: &Place| place.element.as_ref().is_some_and(|e| !e.is_empty());
        if !is_known(&self.at) || (is_drag && !self.to.as_ref().is_some_and(|to| to.found && is_known(to))) {
            return Some("element_unknown");
        }
        self.too_much_to_review.then_some("too_much_to_review")
    }
}
