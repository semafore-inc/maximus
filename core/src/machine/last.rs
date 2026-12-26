//! What was done last, for a server that has forgotten it.
//!
//! A server keeps a lost session for a short time only. After that, "go on" would mean nothing to it. So the core says in a
//! few lines what the last request was, how far it got and which steps ran. It is only something to know: it opens no
//! request, repeats no step and stands for no yes. The text that was typed is not in it.

use std::collections::VecDeque;

use serde_json::{Value, json};

use super::{Core, Ending};
use crate::action::Action;
use crate::observed::Observed;
use crate::text::shortened;
use crate::{approval, card};

const MOST_STEPS: usize = 8;
const LONGEST_STEP: usize = 160;
/// Later, nobody means it any more when they say "go on".
const KEPT_MS: u64 = 30 * 60 * 1_000;

struct Step {
    id: String,
    what: String,
    /// Nothing while it is under way. Then nobody knows whether it worked.
    ending: Option<Ending>,
}

/// It has no `Debug`, because it holds words from the screen and about the request.
#[derive(Default)]
pub(super) struct Last {
    task: String,
    title: String,
    /// `done` or `failed`, once the server has said so.
    end: Option<&'static str>,
    steps: VecDeque<Step>,
    /// When something about it changed last.
    at: u64,
}

impl Last {
    /// The server works on this task. Another one takes the place of the one before.
    pub(super) fn works_on(&mut self, task: &str, title: &str, now: u64) {
        if self.task != task {
            *self = Self { task: task.to_owned(), ..Self::default() };
        }
        if !title.is_empty() {
            title.clone_into(&mut self.title);
        }
        (self.end, self.at) = (None, now);
    }

    pub(super) fn ends(&mut self, task: &str, is_done: bool, now: u64) {
        if self.task == task {
            (self.end, self.at) = (Some(if is_done { "done" } else { "failed" }), now);
        }
    }

    pub(super) fn runs(&mut self, action: &Action, seen: &Observed, now: u64) {
        let what = approval::summary(action, &card::without_marks(seen));
        let what = shortened(what.trim_end_matches('?'), LONGEST_STEP);
        self.steps.push_back(Step { id: action.id.clone(), what, ending: None });
        if self.steps.len() > MOST_STEPS {
            self.steps.pop_front();
        }
        self.at = now;
    }

    pub(super) fn ran(&mut self, id: &str, ending: Ending, now: u64) {
        if let Some(step) = self.steps.iter_mut().find(|step| step.id == id) {
            (step.ending, self.at) = (Some(ending), now);
        }
    }

    pub(super) fn forget(&mut self) {
        *self = Self::default();
    }

    /// Nothing if there is nothing to say, or if it is too long ago.
    fn told(&self, now: u64) -> Option<Value> {
        let ago = now.saturating_sub(self.at);
        if (self.title.is_empty() && self.steps.is_empty()) || ago > KEPT_MS {
            return None;
        }
        let step = |step: &Step| json!({"what": step.what, "status": step.ending.map_or("unknown", Ending::status)});
        Some(json!({
            "title": self.title, "state": self.end.unwrap_or("open"), "ago": ago / 1_000,
            "steps": self.steps.iter().map(step).collect::<Vec<_>>(),
        }))
    }
}

impl Core {
    /// Right after the hello, before anything that the person asks for. A server that still knows more ignores it.
    pub(super) fn send_last(&mut self) {
        let Some(mut payload) = self.last.told(self.now) else { return };
        if let Some(fields) = payload.as_object_mut() {
            fields.extend([("v".to_owned(), json!(1)), ("epoch".to_owned(), json!(self.epoch))]);
        }
        self.send("maximus.last", payload);
    }
}
