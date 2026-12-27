//! Steps from a sentence that the person is still saying. What changes something waits for the end, because the rest may
//! take it back: "make it red, no, blue".

use super::{Core, Item, Stage, Wait};
use crate::harmless::only_moves_around;
use crate::observed::Observed;
use crate::safety::Level;

/// A sentence that is still open so long after the step came is a long one, or a noise that never stops. The step then
/// goes back to the server, which knows more by then. So nothing waits forever, and nothing runs on half a sentence.
const SENTENCE_LIMIT_MS: u64 = 10_000;

/// When a step that needs no question may run.
pub(super) enum Start {
    Now,
    Later(Stage),
    /// Nobody will hear the end of its sentence, or not in time.
    Never,
}

impl Core {
    pub(super) fn when_to_start(&self, item: &Item, seen: &Observed, level: Level) -> Start {
        let action = &item.action;
        let is_harmless = level == Level::Navigate && only_moves_around(action, &seen.at);
        let mut since = item.arrived;
        if action.from_partial
            && !is_harmless
            && let Some(said) = self.asks.words_of(action.ask)
        {
            let Some(said) = said else {
                let until = item.arrived.saturating_add(SENTENCE_LIMIT_MS);
                let is_late = until <= self.now;
                return if is_late { Start::Never } else { Start::Later(Stage::Waiting { until, wait: Wait::End }) };
            };
            if self.asks.is_cut_short(action.ask) {
                return Start::Never;
            }
            // The last words are still on their way to the server, or it has just understood them.
            since = since.max(said);
        }
        let is_clear = is_harmless && action.clause_clear;
        let until = since.saturating_add(self.settings.edit_wait_ms);
        if (action.from_partial || self.asks.is_speaking()) && !is_clear && self.now < until {
            return Start::Later(Stage::Waiting { until, wait: Wait::Time });
        }
        Start::Now
    }

    /// The person is still saying what this step came from, or nobody has understood the end yet.
    pub(super) fn is_being_said(&self, item: &Item) -> bool {
        self.asks.words_of(item.action.ask).is_some_and(|said| said.is_none())
    }
}
