//! Messages that went out, or that the person said no to. The same one does not go out again by itself.
//!
//! Only hashes are kept, so nothing that was written stays here, and it does not have to be forgotten with the rest.

use std::collections::VecDeque;

use sha2::{Digest, Sha256};

use crate::action::{Action, Kind};
use crate::observed::Observed;
use crate::requested::{LONGEST_MESSAGE, Requested};
use crate::text;

/// Messages remembered, the oldest forgotten first. Every one of them went out or was shown to the person.
const MAX_MESSAGES: usize = 1_000;

#[derive(Clone, Debug)]
struct Message {
    /// The newest request at that time.
    ask: u64,
    /// Whom it went to. Nothing if the core cannot tell, and then it may be anybody.
    to: Option<String>,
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

/// Everything on a card that may be a message.
pub(super) fn texts(action: &Action, seen: &Observed) -> Vec<String> {
    let typed = match &action.kind {
        Kind::Type { text, .. } => Some(text),
        _ => None,
    };
    let listed = seen.context.iter().chain(&seen.around).flatten().map(|(_, value)| value);
    let asked_for = action.requested.as_ref().map(|requested| &requested.text);
    typed
        .into_iter()
        .chain(&seen.value)
        .chain(asked_for)
        .chain(listed)
        .filter(|text| !text.trim().is_empty() && text.chars().count() <= LONGEST_MESSAGE)
        .map(|text| hash(text))
        .collect()
}

impl Sent {
    fn add(&mut self, message: Message) {
        self.messages.push_back(message);
        if self.messages.len() > MAX_MESSAGES {
            self.messages.pop_front();
        }
    }

    /// It goes out without a question.
    pub(super) fn goes_out(&mut self, ask: u64, requested: &Requested) {
        self.add(Message { ask, to: Some(hash(&requested.to)), texts: vec![hash(&requested.text)] });
    }

    /// The person answered a card with these texts.
    pub(super) fn answered(&mut self, ask: u64, texts: Vec<String>) {
        if !texts.is_empty() {
            self.add(Message { ask, to: None, texts });
        }
    }

    /// So many went out without a question for this request.
    pub(super) fn count(&self, ask: u64) -> usize {
        self.messages.iter().filter(|message| message.ask == ask && message.to.is_some()).count()
    }

    /// The newest request at the time when this message last went out or got an answer.
    pub(super) fn last(&self, requested: &Requested) -> Option<u64> {
        let (to, text) = (hash(&requested.to), hash(&requested.text));
        let is_same =
            |message: &&Message| message.to.as_ref().is_none_or(|known| *known == to) && message.texts.contains(&text);
        self.messages.iter().filter(is_same).map(|message| message.ask).max()
    }
}
