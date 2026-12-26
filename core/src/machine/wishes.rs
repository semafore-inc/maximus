//! What the person always wants, and what they had remembered, in their own words. The core only passes it on. Nothing here or elsewhere in the core
//! reads it, so it cannot make a step less serious or stand for a yes.

use serde_json::{Value, json};

use super::Core;
use crate::keep;

/// Longer ones count as none. Half of a text can say the opposite of the whole.
const MAX_CHARS: usize = 2_000;
/// Nobody has finished writing after one letter or a short pause, and half a sentence can say the opposite of the whole. A
/// request does not wait for it: it takes the change along.
const REST_MS: u64 = 5_000;

/// No `Debug`, so that it cannot end up in a log.
#[derive(Clone, Default, PartialEq, Eq)]
struct Told {
    text: String,
    /// The lines of the lasting memory, or nothing while it is off.
    facts: Option<Vec<String>>,
}

#[derive(Default)]
pub(super) struct Wishes {
    now: Told,
    /// What the server on this connection knows.
    told: Told,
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

    /// Settings without them change nothing, and neither does a text that is none. A list that is none is no memory.
    pub(super) fn change(&mut self, settings: &Value, now: u64) {
        let given = settings.get("instructions").and_then(Value::as_str).map(str::trim);
        let text = given.map(|text| if text.chars().count() > MAX_CHARS { "" } else { text }.to_owned());
        let new = Told {
            text: text.unwrap_or_else(|| self.now.text.clone()),
            facts: settings.get("facts").map_or_else(|| self.now.facts.clone(), keep::lines),
        };
        if new != self.now {
            self.now = new;
            self.due = Some(now.saturating_add(REST_MS));
        }
    }

    pub(super) fn due(&self) -> Option<u64> {
        self.due
    }

    /// The lines of the lasting memory, or nothing while it is off.
    pub(super) fn facts(&self) -> Option<&[String]> {
        self.now.facts.as_deref()
    }

    /// For a new connection, whose server may know nothing, or something old.
    fn greet(&mut self) -> Option<Told> {
        (self.due, self.told) = (None, Told::default());
        (self.now != self.told || self.ever_told).then(|| self.tell())
    }

    fn rested(&mut self, now: u64) -> Option<Told> {
        self.due.filter(|at| *at <= now)?;
        self.due = None;
        (self.now != self.told).then(|| self.tell())
    }

    /// Whatever is not told yet, however new it is.
    fn pending(&mut self) -> Option<Told> {
        self.due.take()?;
        (self.now != self.told).then(|| self.tell())
    }

    fn tell(&mut self) -> Told {
        self.told.clone_from(&self.now);
        self.ever_told = true;
        self.now.clone()
    }
}

impl Core {
    /// Right after the hello, before anything that the person asked for.
    pub(super) fn send_wishes(&mut self) {
        if let Some(news) = self.wishes.greet() {
            self.send_instructions(news);
        }
    }

    /// Without a connection, a change waits for the next hello.
    pub(super) fn send_changed_wishes(&mut self) {
        if !self.online || !self.linked {
            return;
        }
        if let Some(news) = self.wishes.rested(self.now) {
            self.send_instructions(news);
        }
    }

    /// Right before a request, so that the server never answers it with older ones.
    pub(super) fn send_wishes_first(&mut self) {
        if !self.online || !self.linked {
            return;
        }
        if let Some(news) = self.wishes.pending() {
            self.send_instructions(news);
        }
    }

    fn send_instructions(&mut self, news: Told) {
        let mut payload = json!({"v": 1, "epoch": self.epoch, "text": news.text});
        if let (Some(facts), Some(fields)) = (news.facts, payload.as_object_mut()) {
            fields.insert("facts".to_owned(), json!(facts));
        }
        self.send("maximus.instructions", payload);
    }
}
