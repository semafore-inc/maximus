//! Messages that went out, or that the person said no to. The same one does not go out again by itself.
//!
//! Only hashes are kept, so nothing that was written stays here, and it does not have to be forgotten with the rest.

use std::collections::VecDeque;

use sha2::{Digest, Sha256};

use crate::action::Action;
use crate::intent;
use crate::observed::Observed;
use crate::text;

/// Messages remembered, the oldest forgotten first. Every one of them went out or was shown to the person.
const MAX_MESSAGES: usize = 1_000;
/// Longer ones never go out without a question.
const LONGEST_TEXT: usize = 20_000;

#[derive(Clone, Debug)]
struct Message {
    /// The newest request at that time.
    ask: u64,
    /// Whom it went to. Nothing if the core cannot tell, and then it may be anybody.
    to: Option<String>,
    /// The person was not asked.
    is_unasked: bool,
    /// All texts that may be the message.
    texts: Vec<String>,
}

#[derive(Clone, Debug, Default)]
pub(super) struct Sent {
    messages: VecDeque<Message>,
}

/// The same for words that differ only in signs, capital letters or white space.
fn hash(given: &str) -> String {
    let words = text::words(given).join(" ");
    let content = if words.is_empty() { text::plain(given).trim().to_owned() } else { words };
    Sha256::digest(content.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
}

/// Everything on a card that may be a message, or a name of what goes away.
pub(super) fn on_a_card(action: &Action, seen: &Observed) -> Vec<String> {
    let listed = seen.context.iter().chain(&seen.around).flatten().map(|(_, value)| value);
    let goes = intent::what_goes(action, seen);
    goes.iter()
        .chain(&seen.value)
        .chain(listed)
        .filter(|text| !text.trim().is_empty() && text.chars().count() <= LONGEST_TEXT)
        .map(|text| hash(text))
        .collect()
}

/// Where the step goes, as the window says.
fn place(seen: &Observed) -> Option<String> {
    seen.window.as_deref().and_then(intent::title).map(|title| hash(&title))
}

fn what_goes(action: &Action, seen: &Observed) -> Vec<String> {
    intent::what_goes(action, seen).iter().map(|text| hash(text)).collect()
}

impl Sent {
    fn add(&mut self, message: Message) {
        self.messages.push_back(message);
        if self.messages.len() > MAX_MESSAGES {
            self.messages.pop_front();
        }
    }

    /// It runs without a question.
    pub(super) fn goes_out(&mut self, ask: u64, action: &Action, seen: &Observed) {
        self.add(Message { ask, to: place(seen), is_unasked: true, texts: what_goes(action, seen) });
    }

    /// The person answered a card with these texts.
    pub(super) fn answered(&mut self, ask: u64, texts: Vec<String>) {
        if !texts.is_empty() {
            self.add(Message { ask, to: None, is_unasked: false, texts });
        }
    }

    /// So many ran without a question for this request.
    pub(super) fn count(&self, ask: u64) -> usize {
        self.messages.iter().filter(|message| message.ask == ask && message.is_unasked).count()
    }

    /// The newest request at the time when the same last went out or got an answer.
    pub(super) fn last(&self, action: &Action, seen: &Observed) -> Option<u64> {
        let (to, texts) = (place(seen), what_goes(action, seen));
        let is_same = |message: &&Message| {
            (message.to.is_none() || to.is_none() || message.to == to)
                && texts.iter().all(|text| message.texts.contains(text))
        };
        self.messages.iter().filter(is_same).map(|message| message.ask).max()
    }
}
