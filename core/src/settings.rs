//! The person's choices, given by the app. The server cannot reach them.

use serde_json::Value;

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
}

impl Default for Settings {
    fn default() -> Self {
        Self { resume_after_ms: 1500, edit_wait_ms: 400, request_wait_ms: 10_000, request_idle_ms: 60_000 }
    }
}

impl Settings {
    /// These settings with the given changes. Unknown names and unusable values change nothing.
    #[must_use]
    pub fn changed_by(self, given: &Value) -> Self {
        let number = |name: &str| given.get(name).and_then(Value::as_u64);
        Self {
            resume_after_ms: number("resume_after_ms").map_or(self.resume_after_ms, |v| v.clamp(250, 60_000)),
            edit_wait_ms: number("edit_wait_ms").map_or(self.edit_wait_ms, |v| v.clamp(100, 10_000)),
            request_wait_ms: number("request_wait_ms").map_or(self.request_wait_ms, |v| v.clamp(1_000, 60_000)),
            request_idle_ms: number("request_idle_ms").map_or(self.request_idle_ms, |v| v.clamp(1_000, 600_000)),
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
    }
}
