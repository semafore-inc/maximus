//! The lasting memory: lines that the person asked to have remembered.
//!
//! The app holds the list and writes it. Here is decided whether a line gets into it, and whether the person is asked first.
//! It has nothing to do with the steps: no line runs anything, and no step waits for one.

use std::collections::VecDeque;

use serde_json::{Value, json};

use super::Core;
use crate::permit::Permit;
use crate::{action, approval, effect, keep};

/// Lines of which the core still knows the name, so that they can be taken back.
const MAX_LINES: usize = 64;
/// One request cannot fill the list.
const MAX_FOR_A_REQUEST: usize = 5;
/// How long a question about a line stays without an answer.
const QUESTION_LIMIT_MS: u64 = 60_000;

#[derive(Clone, Copy, PartialEq, Eq)]
enum State {
    /// The person is asked, or will be as soon as no step asks.
    Asking {
        until: u64,
    },
    /// The app was told to save it.
    Saving,
    Saved,
    /// It got a no, could not be saved or was taken back.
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
    /// The question while it shows: its name and its digest.
    card: Option<(String, String)>,
}

#[derive(Default)]
pub(super) struct Keeping {
    lines: VecDeque<Line>,
}

impl Keeping {
    pub(super) fn due(&self) -> Option<u64> {
        let until = |line: &Line| if let State::Asking { until } = line.state { Some(until) } else { None };
        self.lines.iter().filter_map(until).min()
    }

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
        let state = match &read {
            Err(_) => State::Over,
            Ok(line) if self.uses_a_permit(from, message, line) => State::Saving,
            Ok(_) => State::Asking { until: self.now.saturating_add(QUESTION_LIMIT_MS) },
        };
        if let (Ok(text), State::Saving) = (&read, state) {
            self.out.push(effect::keep(&id, text));
        }
        let refused = read.as_ref().err().copied();
        let line = Line { id, from, text: read.unwrap_or_default(), state, told: None, card: None };
        self.keeping.lines.push_back(line);
        if self.keeping.lines.len() > MAX_LINES {
            self.keeping.lines.pop_front();
        }
        if let Some(reason) = refused {
            self.tell_kept(self.keeping.lines.len().saturating_sub(1), "refused", reason);
        }
    }

    /// Whether the person's own words ask for just this line. The permit that says so is good for nothing else then.
    fn uses_a_permit(&mut self, from: u64, message: &Value, line: &str) -> bool {
        let Some(id) = action::name(message.get("permit")) else { return false };
        // The end of the sentence may have changed what it means.
        let is_unsure = self.unsure_until.is_some_and(|until| until > self.now) && self.last_spoken >= Some(from);
        if is_unsure || self.cut_off >= Some(from) {
            return false;
        }
        let typed = self.typed_after(0);
        let is_good = |permit: &Permit| {
            permit.from == from && permit.keeps(line) && (self.has_unheard || permit.is_named_in(&typed))
        };
        let is_asked_for = self.permits.get(&id).and_then(Option::as_ref).is_some_and(is_good);
        if is_asked_for {
            self.permits.insert(id, None);
        }
        is_asked_for
    }

    /// The line, or why it cannot be saved.
    fn fitting_line(&self, from: u64, given: &Value) -> Result<String, &'static str> {
        let facts = self.wishes.facts().ok_or("off")?;
        let line = keep::line(given)?;
        let on_the_way = self.keeping.texts(|state| matches!(state, State::Asking { .. } | State::Saving));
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
            State::Asking { .. } => self.end_question(at, "denied", ""),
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

    /// Whether this was the answer to a question about a line.
    pub(super) fn answer_about_a_line(&mut self, event: &Value) -> bool {
        let text = |name: &str| event.get(name).and_then(Value::as_str);
        let is_it = |line: &Line| {
            line.card.as_ref().is_some_and(|(name, digest)| {
                text("approval") == Some(name.as_str()) && text("digest") == Some(digest.as_str())
            })
        };
        let Some(at) = self.keeping.lines.iter().position(is_it) else { return false };
        match event.get("yes") {
            Some(Value::Bool(true)) => {
                self.hide_question(at);
                if let Some(line) = self.keeping.lines.get_mut(at) {
                    line.state = State::Saving;
                    self.out.push(effect::keep(&line.id, &line.text));
                }
            }
            Some(Value::Bool(false)) => self.end_question(at, "denied", ""),
            _ => {}
        }
        true
    }

    /// After a Stop, the server does not need to hear about it.
    pub(super) fn drop_questions(&mut self) {
        self.hide_questions();
        for at in 0..self.keeping.lines.len() {
            if let Some(line) = self.keeping.lines.get_mut(at).filter(|line| matches!(line.state, State::Asking { .. }))
            {
                line.state = State::Over;
            }
        }
    }

    /// Ends the questions that nobody answered, and all of them once memory is off.
    pub(super) fn end_old_questions(&mut self) {
        let is_off = self.wishes.facts().is_none();
        for at in 0..self.keeping.lines.len() {
            match self.keeping.lines.get(at).map(|line| line.state) {
                Some(State::Asking { .. }) if is_off => self.end_question(at, "refused", "off"),
                Some(State::Asking { until }) if until <= self.now => self.end_question(at, "denied", "no_answer"),
                _ => {}
            }
        }
    }

    /// One question at a time, or a spoken yes could mean either. Those of the steps come first.
    pub(super) fn show_a_question(&mut self) {
        let shown = self.keeping.lines.iter().position(|line| line.card.is_some());
        let is_taken = self.queue.front().is_some_and(|item| item.question().is_some());
        match (shown, is_taken) {
            (Some(at), true) => self.hide_question(at),
            (None, false) => {
                let is_waiting = |line: &&mut Line| matches!(line.state, State::Asking { .. });
                if let Some(line) = self.keeping.lines.iter_mut().find(is_waiting) {
                    // A new name each time, so that a yes counts only for a card that shows.
                    self.approvals = self.approvals.saturating_add(1);
                    let (name, digest) = (format!("ap{}", self.approvals), approval::digest_of_a_line(&line.text));
                    self.out.push(effect::ask_about_a_line(&name, &digest, &line.text));
                    line.card = Some((name, digest));
                }
            }
            _ => {}
        }
    }

    fn end_question(&mut self, at: usize, status: &'static str, reason: &'static str) {
        self.hide_question(at);
        let Some(line) = self.keeping.lines.get_mut(at) else { return };
        line.state = State::Over;
        self.tell_kept(at, status, reason);
    }

    /// Before a step asks, so that there are never two cards.
    pub(super) fn hide_questions(&mut self) {
        for at in 0..self.keeping.lines.len() {
            self.hide_question(at);
        }
    }

    fn hide_question(&mut self, at: usize) {
        if let Some((name, _)) = self.keeping.lines.get_mut(at).and_then(|line| line.card.take()) {
            self.out.push(effect::approval_hide(&name));
        }
    }

    /// The server asks again if its question or the answer may have been lost with a connection.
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
