//! What the person always wants, in their own words. The core only passes it on. Nothing here or elsewhere in the core
//! reads it, so it cannot make a step less serious or stand for a yes.

use serde_json::{Value, json};

use super::Core;

/// Longer ones count as none. Half of a text can say the opposite of the whole.
const MAX_CHARS: usize = 2_000;
/// Nobody has finished writing after one letter, and each change makes the model read everything again.
const REST_MS: u64 = 1_000;

/// No `Debug`, so that it cannot end up in a log.
#[derive(Default)]
pub(super) struct Wishes {
    text: String,
    /// What the server on this connection knows.
    told: String,
    /// A server that continues the task may still know older ones.
    ever_told: bool,
    /// When a change is old enough to be sent.
    due: Option<u64>,
}

impl Wishes {
    pub(super) fn new(settings: &Value) -> Self {
        let mut new = Self::default();
        new.change(settings, 0);
        new.due = None;
        new
    }

    /// Settings without them, or with something else in their place, change nothing.
    pub(super) fn change(&mut self, settings: &Value, now: u64) {
        let Some(given) = settings.get("instructions").and_then(Value::as_str).map(str::trim) else { return };
        let text = if given.chars().count() > MAX_CHARS { "" } else { given };
        if text != self.text {
            text.clone_into(&mut self.text);
            self.due = Some(now.saturating_add(REST_MS));
        }
    }

    pub(super) fn due(&self) -> Option<u64> {
        self.due
    }

    /// For a new connection, whose server may know nothing, or something old.
    fn greet(&mut self) -> Option<&str> {
        (self.due, self.told) = (None, String::new());
        (!self.text.is_empty() || self.ever_told).then(|| self.tell())
    }

    fn rested(&mut self, now: u64) -> Option<&str> {
        self.due.filter(|at| *at <= now)?;
        self.due = None;
        (self.text != self.told).then(|| self.tell())
    }

    fn tell(&mut self) -> &str {
        self.told.clone_from(&self.text);
        self.ever_told = true;
        &self.text
    }
}

impl Core {
    /// Right after the hello, before anything that the person asked for.
    pub(super) fn send_wishes(&mut self) {
        if let Some(text) = self.wishes.greet().map(str::to_owned) {
            self.send_instructions(&text);
        }
    }

    /// Without a connection, a change waits for the next hello.
    pub(super) fn send_changed_wishes(&mut self) {
        if !self.online || !self.linked {
            return;
        }
        if let Some(text) = self.wishes.rested(self.now).map(str::to_owned) {
            self.send_instructions(&text);
        }
    }

    fn send_instructions(&mut self, text: &str) {
        self.send("maximus.instructions", json!({"v": 1, "epoch": self.epoch, "text": text}));
    }
}
