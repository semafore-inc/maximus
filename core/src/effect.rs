//! What the core asks the app to do.

use serde_json::{Value, json};

use crate::action::{Action, Kind};
use crate::observed::Observed;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum BarState {
    Idle,
    Listening,
    Working,
    Review,
    Paused,
    Offline,
}

impl BarState {
    fn name(self) -> &'static str {
        match self {
            Self::Idle => "idle",
            Self::Listening => "listening",
            Self::Working => "working",
            Self::Review => "review",
            Self::Paused => "paused",
            Self::Offline => "offline",
        }
    }
}

/// Why pictures of the screen are sent.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum View {
    /// Only for what the person asked.
    Request,
    /// All the time, because the person chose that.
    Live,
}

impl View {
    pub(crate) fn name(self) -> &'static str {
        match self {
            Self::Request => "request",
            Self::Live => "live",
        }
    }
}

/// Why the live view does not run.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Why {
    Paused,
    Unavailable,
    Offline,
    NotReady,
    Unsupported,
    Silent,
}

impl Why {
    fn name(self) -> &'static str {
        match self {
            Self::Paused => "paused",
            Self::Unavailable => "unavailable",
            Self::Offline => "offline",
            Self::NotReady => "not_ready",
            Self::Unsupported => "unsupported",
            Self::Silent => "silent",
        }
    }

    fn text(self) -> &'static str {
        match self {
            Self::Paused => "Paused. Your screen is not being sent",
            Self::Unavailable => "The screen is locked or asleep, so it is not being sent",
            Self::Offline => "No connection. Your screen is not being sent",
            Self::NotReady => "Getting ready. Your screen is not being sent",
            Self::Unsupported => "This server has no live view. It sees your screen only while it works on a request",
            Self::Silent => "The server does not answer, so the live view is off. Ask for something to start it",
        }
    }
}

/// What is sent of the screen, and what the person is told about it.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(crate) struct Pictures {
    /// Not set if nothing is sent.
    pub view: Option<View>,
    pub why: Option<Why>,
    pub place: Option<String>,
    pub rate: Option<u64>,
    /// The server wants the names of the controls, too.
    pub names: bool,
}

impl Pictures {
    fn text(&self) -> Option<String> {
        let place = self.place.as_deref().unwrap_or("the Maximus server");
        match self.view {
            Some(View::Live) => Some(format!("Your screen is being sent to {place} all the time")),
            Some(View::Request) => Some(format!("Your screen is being sent to {place} for this request")),
            None => self.why.map(|why| why.text().to_owned()),
        }
    }
}

pub(crate) fn check_target(action: &Action, number: u64) -> Value {
    let mut effect = json!({
        "effect": "check_target", "id": action.id, "check": number, "display": action.display,
        "target": action.target().map(crate::action::Target::to_json),
    });
    let points = match &action.kind {
        Kind::Click { at, .. } | Kind::Scroll { at, .. } => vec![("x", at.x), ("y", at.y)],
        Kind::Drag { from, to, .. } => vec![("x", from.x), ("y", from.y), ("x2", to.x), ("y2", to.y)],
        // For an app, the name is enough. Without a point, the app reads the control that has the keyboard focus.
        _ => Vec::new(),
    };
    if let Some(fields) = effect.as_object_mut() {
        if let Kind::OpenApp { app } = &action.kind {
            fields.insert("app".to_owned(), json!(app));
        }
        fields.extend(points.into_iter().map(|(name, v)| (name.to_owned(), json!(v))));
    }
    effect
}

/// An app is opened by the bundle that was judged, since its name could lead to another one.
pub(crate) fn perform(action: &Action, seen: &Observed) -> Value {
    let mut fields = action.to_json();
    if let (Kind::OpenApp { .. }, Some(bundle), Some(fields)) = (&action.kind, &seen.at.bundle, fields.as_object_mut())
    {
        fields.insert("bundle".to_owned(), json!(bundle));
    }
    json!({"effect": "perform", "id": action.id, "action": fields})
}

pub(crate) fn overlay(action: &Action) -> Value {
    match &action.kind {
        Kind::Clear { ids: Some(ids) } => json!({"effect": "clear", "ids": ids}),
        Kind::Clear { ids: None } => json!({"effect": "clear"}),
        _ => json!({"effect": "draw", "action": action.to_json()}),
    }
}

pub(crate) fn release_all() -> Value {
    json!({"effect": "release_all"})
}

pub(crate) fn approval_hide(approval: &str) -> Value {
    json!({"effect": "approval_hide", "approval": approval})
}

/// The app saves this line of the lasting memory, and shows it with a way to take it back.
pub(crate) fn keep(id: &str, line: &str) -> Value {
    json!({"effect": "keep", "id": id, "text": line})
}

pub(crate) fn keep_undo(id: &str) -> Value {
    json!({"effect": "keep_undo", "id": id})
}

pub(crate) fn ask_about_a_line(approval: &str, digest: &str, line: &str) -> Value {
    let (question, rows) = ("Remember this?", json!([{"name": "Remember", "value": crate::text::visible(line)}]));
    json!({"effect": "approval_show", "approval": approval, "digest": digest, "about": "memory", "summary": question,
        "details": rows, "card": {"sentence": question, "lines": rows, "about": digest}})
}

/// `may_undo`: the text is about a step that nobody asked for, and it may be possible to undo it.
pub(crate) fn bar(state: BarState, text: &str, may_undo: bool) -> Value {
    let mut effect = json!({"effect": "bar", "state": state.name(), "text": text});
    if let Some(fields) = effect.as_object_mut().filter(|_| may_undo) {
        fields.insert("undo".to_owned(), json!(true));
    }
    effect
}

/// The same effect turns the pictures on and says what to show while they are, so the app cannot do one without the
/// other.
pub(crate) fn capture(pictures: &Pictures) -> Value {
    let mut effect = json!({"effect": "capture", "on": pictures.view.is_some()});
    let fields = [
        ("view", pictures.view.map(|view| json!(view.name()))),
        ("why", pictures.why.map(|why| json!(why.name()))),
        ("to", pictures.place.as_ref().map(|place| json!(place))),
        ("rate", pictures.rate.map(|rate| json!(rate))),
        ("names", pictures.names.then_some(json!(true))),
        ("text", pictures.text().map(|text| json!(text))),
    ];
    if let Some(all) = effect.as_object_mut() {
        all.extend(fields.into_iter().filter_map(|(name, value)| Some((name.to_owned(), value?))));
    }
    effect
}

pub(crate) fn send(track: &str, payload: Value) -> Value {
    json!({"effect": "send", "track": track, "payload": payload})
}

pub(crate) fn epoch(epoch: u64) -> Value {
    json!({"effect": "epoch", "epoch": epoch})
}

pub(crate) fn wake(at_ms: u64) -> Value {
    json!({"effect": "wake", "at_ms": at_ms})
}
