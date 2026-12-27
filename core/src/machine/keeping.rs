//! The lasting memory: lines that the person asked to have remembered.
//!
//! The app holds the list and writes it. Here is decided whether a line may get into it. Nobody is asked, because the person
//! asked for it: they see the line, and can take it back. It has nothing to do with the steps: no line runs anything, and no
//! step waits for one.

use std::collections::VecDeque;

use serde_json::{Value, json};

use super::Core;
use crate::{action, effect, keep};

/// Lines of which the core still knows the name, so that they can be taken back.
const MAX_LINES: usize = 64;
/// One request cannot fill the list.
const MAX_FOR_A_REQUEST: usize = 5;

#[derive(Clone, Copy, PartialEq, Eq)]
enum State {
    /// The app was told to save it.
    Saving,
    Saved,
    /// It did not fit, could not be saved or was taken back.
    Over,
}

/// No `Debug`, so that it cannot end up in a log.
struct Line {
    id: String,
    /// The request whose words asked for it.
    from: u64,
    text: String,
    state: State,
    /// The status and the reason that the server was told last.
    told: Option<(&'static str, &'static str)>,
}

#[derive(Default)]
pub(super) struct Keeping {
    lines: VecDeque<Line>,
}

impl Keeping {
    fn position(&self, id: &str) -> Option<usize> {
        self.lines.iter().position(|line| line.id == id)
    }

    fn texts(&self, is_wanted: impl Fn(State) -> bool) -> Vec<String> {
        self.lines.iter().filter(|line| is_wanted(line.state)).map(|line| line.text.clone()).collect()
    }
}

impl Core {
    pub(super) fn keep_message(&mut self, message: &Value) {
        let from = message.get("from").and_then(Value::as_u64).filter(|from| self.asks.has_words(*from));
        let (Some(from), Some(id)) = (from, action::name(message.get("id"))) else { return };
        if !self.is_current(message) {
            return;
        }
        let known = self.keeping.position(&id);
        // Whatever is not a clear "no" takes it back.
        if message.get("undo").is_some_and(|v| !matches!(v, Value::Null | Value::Bool(false))) {
            if let Some(at) = known {
                self.take_back(at);
            }
        } else if let Some(at) = known {
            self.tell_again(at);
        } else {
            self.keep_line(id, from, message);
        }
    }

    fn keep_line(&mut self, id: String, from: u64, message: &Value) {
        let read = self.fitting_line(from, message.get("text").unwrap_or(&Value::Null));
        let refused = read.as_ref().err().copied();
        let state = if refused.is_some() { State::Over } else { State::Saving };
        let line = Line { id, from, text: read.unwrap_or_default(), state, told: None };
        if refused.is_none() {
            self.out.push(effect::keep(&line.id, &line.text));
        }
        self.keeping.lines.push_back(line);
        if self.keeping.lines.len() > MAX_LINES {
            self.keeping.lines.pop_front();
        }
        if let Some(reason) = refused {
            self.tell_kept(self.keeping.lines.len().saturating_sub(1), "refused", reason);
        }
    }

    /// The line, or why it cannot be saved.
    fn fitting_line(&self, from: u64, given: &Value) -> Result<String, &'static str> {
        let facts = self.wishes.facts().ok_or("off")?;
        let line = keep::line(given)?;
        let on_the_way = self.keeping.texts(|state| state == State::Saving);
        if keep::is_known(facts, &line) || keep::is_known(&on_the_way, &line) {
            return Err("known");
        }
        if self.keeping.lines.iter().filter(|line| line.from == from).count() >= MAX_FOR_A_REQUEST {
            return Err("too_many");
        }
        if facts.len().saturating_add(on_the_way.len()) >= keep::MOST { Err("full") } else { Ok(line) }
    }

    fn take_back(&mut self, at: usize) {
        let Some(line) = self.keeping.lines.get(at) else { return };
        match line.state {
            State::Saving | State::Saved => self.out.push(effect::keep_undo(&line.id)),
            State::Over => self.tell_again(at),
        }
    }

    /// The app saved a line, could not, or took it out again, also because the person pressed Undo.
    pub(super) fn kept(&mut self, event: &Value) {
        let id = event.get("id").and_then(Value::as_str).unwrap_or_default();
        let Some(at) = self.keeping.position(id) else { return };
        let Some(line) = self.keeping.lines.get_mut(at) else { return };
        let (state, status) = match (line.state, event.get("saved") == Some(&Value::Bool(true))) {
            (State::Saving, true) => (State::Saved, "saved"),
            (State::Saving, false) => (State::Over, "failed"),
            (State::Saved, false) => (State::Over, "undone"),
            _ => return,
        };
        line.state = state;
        self.tell_kept(at, status, "");
    }

    /// The server asks again if the line or the answer may have been lost with a connection.
    fn tell_again(&mut self, at: usize) {
        if let Some((status, reason)) = self.keeping.lines.get(at).and_then(|line| line.told) {
            self.tell_kept(at, status, reason);
        }
    }

    fn tell_kept(&mut self, at: usize, status: &'static str, reason: &'static str) {
        let Some(line) = self.keeping.lines.get_mut(at) else { return };
        line.told = Some((status, reason));
        let mut payload = json!({"v": 1, "epoch": self.epoch, "id": line.id, "status": status});
        if let (false, Some(fields)) = (reason.is_empty(), payload.as_object_mut()) {
            fields.insert("reason".to_owned(), json!(reason));
        }
        self.send("maximus.kept", payload);
    }
}
