//! A step that ran although nobody asked for it.
//!
//! The server may look at a step once more beside the work, and that can take longer than the step. Its news only ever
//! takes something away: what follows stops, and the request is over. What the person reads is the core's own sentence
//! about the real control, never text from the server.

use std::collections::VecDeque;

use serde_json::Value;

use super::{Core, Item, TaskState};
use crate::approval;
use crate::card;
use crate::intent::Effect;
use crate::observed::Observed;

/// Steps that the news can still be about.
const MOST_STEPS: usize = 32;

/// A step that ran without a question.
struct Step {
    id: String,
    ask: Option<u64>,
    sentence: String,
    may_undo: bool,
}

/// What the person reads until something newer is under way.
struct Notice {
    text: String,
    may_undo: bool,
    /// The newest request at that time.
    newest: u64,
}

/// It has no `Debug`, because the sentences hold names from the screen.
#[derive(Default)]
pub(super) struct Unasked {
    steps: VecDeque<Step>,
    notice: Option<Notice>,
}

/// A message is out, money is gone, and what is deleted for good does not come back.
fn can_be_undone(effect: Effect) -> bool {
    matches!(effect, Effect::None | Effect::Access)
}

impl Unasked {
    /// This step runs now.
    /// - `sends`: it may send something.
    /// - `judged`: what the server's judgement says that it does.
    pub(super) fn runs(&mut self, item: &Item, seen: &Observed, sends: bool, judged: Option<Effect>) {
        // Whoever said yes to it did ask for it.
        if item.asked.is_some() {
            return;
        }
        let what = approval::summary(&item.action, &card::without_marks(seen));
        self.steps.push_back(Step {
            id: item.action.id.clone(),
            ask: item.action.ask,
            sentence: format!("You did not ask for this: {}", what.trim_end_matches('?')),
            may_undo: !sends && item.action.effect.into_iter().chain(judged).all(can_be_undone),
        });
        if self.steps.len() > MOST_STEPS {
            self.steps.pop_front();
        }
    }

    fn take(&mut self, id: &str) -> Option<Step> {
        let at = self.steps.iter().position(|step| step.id == id)?;
        self.steps.remove(at)
    }

    pub(super) fn forget(&mut self) {
        *self = Self::default();
    }

    /// The person asks for something new on purpose, or the work for a newer request has an answer.
    pub(super) fn hide(&mut self) {
        self.notice = None;
    }

    /// The server took up this request.
    pub(super) fn hide_for(&mut self, ask: u64) {
        self.notice.take_if(|notice| ask > notice.newest);
    }

    /// The sentence, and whether to offer to undo the step.
    pub(super) fn shown(&self) -> Option<(&str, bool)> {
        self.notice.as_ref().map(|notice| (notice.text.as_str(), notice.may_undo))
    }
}

impl Core {
    /// Nobody asked for this step. Whatever was planned after it stops, also for a newer request, because it was planned
    /// on a screen that nobody wanted. The newer request itself stays open.
    pub(super) fn unasked_message(&mut self, message: &Value) {
        if !self.is_current(message) {
            return;
        }
        let Some(step) = message.get("id").and_then(Value::as_str).and_then(|id| self.unasked.take(id)) else { return };
        self.drop_work("not_asked_for");
        self.reply.clear();
        if let Some(ask) = step.ask {
            self.finish_up_to(ask);
        }
        self.drop_settled("not_asked_for");
        let effect = message.get("effect").and_then(Value::as_str).and_then(Effect::parse);
        self.unasked.notice = Some(Notice {
            text: step.sentence,
            may_undo: step.may_undo && effect.is_some_and(can_be_undone),
            newest: self.asks.newest(),
        });
    }

    /// An answer to a newer request takes the place of the sentence. One about the work that ended does not.
    pub(super) fn answer_hides_the_notice(&mut self) {
        if self.task.as_ref().is_some_and(|task| task.state == TaskState::Working) {
            self.unasked.hide();
        }
    }
}
