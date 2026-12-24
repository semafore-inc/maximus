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

pub(crate) fn bar(state: BarState, text: &str) -> Value {
    json!({"effect": "bar", "state": state.name(), "text": text})
}

pub(crate) fn capture(on: bool) -> Value {
    json!({"effect": "capture", "on": on})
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
