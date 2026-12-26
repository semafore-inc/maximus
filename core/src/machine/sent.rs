//! Messages that went out, or that the person said no to. The same one does not go out again by itself.
//!
//! Only hashes are kept, so nothing that was written stays here, and it does not have to be forgotten with the rest.

use std::collections::{HashSet, VecDeque};

use sha2::{Digest, Sha256};

use crate::action::Action;
use crate::intent;
use crate::observed::Observed;
use crate::text;

/// Messages remembered, the oldest forgotten first. Every one of them went out or was shown to the person.
const MAX_MESSAGES: usize = 1_000;
/// Longer ones never go out without a question.
const LONGEST_TEXT: usize = 20_000;
/// Of all cards that took the place of one another, the oldest forgotten first.
const MAX_TEXTS: usize = 4_096;

/// How it ended.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum End {
    /// It went out, and the person was not asked.
    Unasked,
    /// The person said yes to a card with it.
    Yes,
    /// They said no, or the card was taken away before they said anything.
    No,
}

/// Something that would go out or go away.
#[derive(Clone, Debug)]
pub(super) struct Message {
    /// What says whom it is for: the window, and the name in the permit. Empty if the core cannot tell.
    to: Vec<String>,
    /// The names of the fields. One of them may say whom it is for, or only "Message".
    fields: Vec<String>,
    /// All texts that may be the message.
    texts: Vec<String>,
}

#[derive(Clone, Debug)]
struct Past {
    /// The newest request at that time.
    ask: u64,
    end: End,
    message: Message,
}

#[derive(Clone, Debug, Default)]
pub(super) struct Sent {
    messages: VecDeque<Past>,
}

/// The same for words that differ only in signs, capital letters or white space.
fn hash(given: &str) -> String {
    let words = text::words(given).join(" ");
    let content = if words.is_empty() { text::plain(given).trim().to_owned() } else { words };
    Sha256::digest(content.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
}

fn hashed<'a>(all: impl Iterator<Item = &'a String>) -> Vec<String> {
    all.filter(|text| !text.trim().is_empty()).map(|text| hash(text)).collect()
}

fn share_one(some: &[String], others: &[String]) -> bool {
    some.iter().any(|one| others.contains(one))
}

fn holds_all(some: &[String], others: &[String]) -> bool {
    others.iter().all(|one| some.contains(one))
}

impl Message {
    /// What the step would send or delete. `name` is the one in its permit.
    pub(super) fn of(action: &Action, seen: &Observed, name: Option<&str>) -> Self {
        let window = seen.window.as_deref().and_then(intent::title);
        let listed = seen.fields.iter().flatten().map(|(name, _)| name);
        Self {
            to: hashed(window.iter().chain(name.map(str::to_owned).iter())),
            fields: hashed(std::iter::once(&seen.at.label).chain(&seen.at.names).chain(listed)),
            texts: hashed(intent::what_goes(action, seen).iter()),
        }
    }

    /// The same with everything on the card, because each of the texts may be the message.
    pub(super) fn on_a_card(action: &Action, seen: &Observed, name: Option<&str>) -> Self {
        let mut message = Self::of(action, seen, name);
        let listed = seen.context.iter().chain(&seen.around).flatten().map(|(_, value)| value);
        let all = seen.value.iter().chain(listed).filter(|text| text.chars().count() <= LONGEST_TEXT);
        message.texts.extend(hashed(all));
        message
    }

    /// Its names are the same, whatever the texts are.
    pub(super) fn has_the_names_of(&self, other: &Self) -> bool {
        self.to == other.to && self.fields == other.fields
    }

    /// This card took the place of the other one, which nobody answered. Its texts are on record with this one.
    pub(super) fn instead_of(mut self, other: Self) -> Self {
        let known: HashSet<String> = self.texts.iter().cloned().collect();
        self.texts.extend(other.texts.into_iter().filter(|text| !known.contains(text)));
        self.texts.truncate(MAX_TEXTS);
        self
    }

    /// It may be for the same person. One chat can have several names, so a window may be called like a field elsewhere.
    fn may_be_for_the_same(&self, other: &Self) -> bool {
        self.to.is_empty()
            || other.to.is_empty()
            || share_one(&self.to, &other.to)
            || share_one(&self.to, &other.fields)
            || share_one(&self.fields, &other.to)
    }
}

impl Past {
    fn stops(&self, next: &Message) -> bool {
        let is_for_the_same = self.message.may_be_for_the_same(next);
        // A card shows the whole window, so all of the new texts have to be on it.
        let is_on_it = holds_all(&self.message.texts, &next.texts);
        match self.end {
            End::Unasked => is_for_the_same && (is_on_it || holds_all(&next.texts, &self.message.texts)),
            End::Yes => is_on_it,
            // Another text is no way round a no.
            End::No => is_for_the_same || is_on_it,
        }
    }
}

impl Sent {
    fn add(&mut self, ask: u64, end: End, message: Message) {
        self.messages.push_back(Past { ask, end, message });
        if self.messages.len() > MAX_MESSAGES {
            self.messages.pop_front();
        }
    }

    /// It runs without a question.
    pub(super) fn goes_out(&mut self, ask: u64, message: Message) {
        self.add(ask, End::Unasked, message);
    }

    /// The person answered a card with it.
    pub(super) fn answered(&mut self, ask: u64, message: Message, yes: bool) {
        self.add(ask, if yes { End::Yes } else { End::No }, message);
    }

    /// These cards went away before the person said anything. Nobody said yes to them.
    pub(super) fn never_answered(&mut self, cards: Vec<(u64, Message)>) {
        cards.into_iter().for_each(|(ask, message)| self.add(ask, End::No, message));
    }

    /// So many ran without a question for this request.
    pub(super) fn count(&self, ask: u64) -> usize {
        self.messages.iter().filter(|past| past.ask == ask && past.end == End::Unasked).count()
    }

    /// The newest request at the time of whatever stops this one from going out by itself.
    pub(super) fn last(&self, next: &Message) -> Option<u64> {
        self.messages.iter().filter(|past| past.stops(next)).map(|past| past.ask).max()
    }
}
