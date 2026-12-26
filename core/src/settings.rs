//! The person's choices, given by the app. The server cannot reach them.

use serde_json::Value;

use crate::effect::View;

/// The most pictures a second that anybody can ask for.
pub(crate) const MAX_RATE: u64 = 30;

/// Values outside a sensible range are brought back into it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Settings {
    /// How long after the person's last mouse or keyboard input work carries on.
    pub resume_after_ms: u64,
    /// How long an edit from unfinished speech waits for a correction.
    pub edit_wait_ms: u64,
    /// How long a request stays open without any answer from the server.
    pub request_wait_ms: u64,
    /// How long an open request may go without any news from the server. Nothing pauses this time, except that it stops
    /// while there is no connection.
    pub request_idle_ms: u64,
    /// Whether the screen is also sent while there is no request.
    pub view: View,
    /// The most pictures a second while it is.
    pub live_rate: u64,
    /// How long the live view goes on when the server does not confirm what it saw. It does so every 5 seconds, and one
    /// that comes late must not stop it.
    pub live_wait_ms: u64,
}

/// What the app must do before anything that matters runs without a question: say that words broke off, which app is in
/// front, and which text and files go out.
const PROTECTIONS: [&str; 4] = ["cut", "front", "fields", "files"];

/// The app named all of them in `tells` when it made the core. One that does not know them gets a question instead.
pub(crate) fn protects_messages(given: &Value) -> bool {
    let told = given.get("tells").and_then(Value::as_array);
    told.is_some_and(|told| PROTECTIONS.iter().all(|name| told.iter().any(|t| t == name)))
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            resume_after_ms: 1500,
            edit_wait_ms: 400,
            request_wait_ms: 10_000,
            request_idle_ms: 60_000,
            view: View::Request,
            live_rate: 10,
            live_wait_ms: 15_000,
        }
    }
}

impl Settings {
    /// These settings with the given changes. Unknown names and unusable values change nothing, except that a `view` that
    /// is not known is the one that shows less.
    #[must_use]
    pub fn changed_by(self, given: &Value) -> Self {
        let number = |name: &str| given.get(name).and_then(Value::as_u64);
        Self {
            resume_after_ms: number("resume_after_ms").map_or(self.resume_after_ms, |v| v.clamp(250, 60_000)),
            edit_wait_ms: number("edit_wait_ms").map_or(self.edit_wait_ms, |v| v.clamp(100, 10_000)),
            request_wait_ms: number("request_wait_ms").map_or(self.request_wait_ms, |v| v.clamp(1_000, 60_000)),
            request_idle_ms: number("request_idle_ms").map_or(self.request_idle_ms, |v| v.clamp(1_000, 600_000)),
            view: given.get("view").map_or(self.view, |v| if v == "live" { View::Live } else { View::Request }),
            live_rate: number("live_rate").map_or(self.live_rate, |v| v.clamp(1, MAX_RATE)),
            live_wait_ms: number("live_wait_ms").map_or(self.live_wait_ms, |v| v.clamp(10_000, 60_000)),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn odd_values_do_no_harm() {
        let base = Settings::default();
        assert_eq!(base.changed_by(&json!({"resume_after_ms": -1, "edit_wait_ms": "soon", "x": 1})), base);
        assert_eq!(base.changed_by(&json!(null)), base);
        assert_eq!(base.changed_by(&json!({"resume_after_ms": 0})).resume_after_ms, 250);
        assert_eq!(base.changed_by(&json!({"edit_wait_ms": u64::MAX})).edit_wait_ms, 10_000);
        assert_eq!(base.changed_by(&json!({"request_idle_ms": u64::MAX})).request_idle_ms, 600_000);
        assert_eq!(base.changed_by(&json!({"request_idle_ms": 0})).request_idle_ms, 1_000);
        assert_eq!(base.changed_by(&json!({"live_rate": 0})).live_rate, 1);
        assert_eq!(base.changed_by(&json!({"live_rate": 1000})).live_rate, 30);
        assert_eq!(base.changed_by(&json!({"live_wait_ms": 0})).live_wait_ms, 10_000);
        assert_eq!(base.changed_by(&json!({"live_wait_ms": u64::MAX})).live_wait_ms, 60_000);
    }

    #[test]
    fn only_the_right_word_chooses_the_live_view() {
        let live = Settings::default().changed_by(&json!({"view": "live"}));
        assert_eq!(live.view, View::Live);
        assert_eq!(live.changed_by(&json!({"live_rate": 5})).view, View::Live);
        for odd in [json!(null), json!("Live"), json!(true), json!(["live"]), json!("request")] {
            assert_eq!(live.changed_by(&json!({"view": odd})).view, View::Request);
        }
    }
}
