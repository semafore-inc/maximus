//! Text that Maximus typed and that may still wait to be sent. A button without a name next to it may send it.
//!
//! Only hashes are kept, so nothing that was written stays here, and it does not have to be forgotten with the rest.

use std::collections::{HashSet, VecDeque};

use super::events::short_hash;
use crate::observed::{Observed, Place};
use crate::text::{plain, words};

/// Texts remembered, the oldest forgotten first.
const MAX_TEXTS: usize = 500;
/// So many words in a row are enough to find it again, because a field may change some, and a window may show only a part.
const RUN: usize = 3;
/// More of a long text is not needed to find it.
const LONGEST: usize = 2_000;

type Hash = [u8; 16];

/// What a text can be found by.
enum Trace {
    /// Every run of its words, and its first word and first two words, for one that was cut off.
    Runs { runs: HashSet<Hash>, starts: [Hash; 2] },
    /// One of a word or two, or of signs only. So many words or characters at an end of what is shown have to be it.
    Short { words: usize, characters: usize, all: Hash },
    /// It was typed letter by letter, so there is no whole text to look for, but its field holds something then. Nothing
    /// for a field without a name, because that is not told from other text.
    Letters { field: Option<Hash> },
}

struct Typed {
    app: String,
    window: Option<Hash>,
    trace: Trace,
    /// A step that can have sent it is done. It still waits if it is still in a field.
    may_be_sent: bool,
}

/// What one part of a window shows. It is taken apart once, and not again for every text that is remembered.
struct Shown {
    /// The words that run through a window, and not what is in a field.
    is_running: bool,
    name: Hash,
    words: Vec<String>,
    signs: Vec<char>,
    runs: Vec<Hash>,
    all: Hash,
}

impl Shown {
    fn of(name: &str, text: &str) -> Self {
        let words = words(&plain(text));
        Self {
            is_running: name == "Text",
            name: short_hash(&plain(name)),
            signs: signs(text),
            runs: words.windows(RUN).map(hash).collect(),
            all: hash(&words),
            words,
        }
    }
}

#[derive(Default)]
pub(super) struct OwnText {
    typed: VecDeque<Typed>,
}

/// The bundle, or the name of an app that has none.
pub(super) fn app(place: &Place) -> String {
    place.bundle.as_ref().unwrap_or(&place.app).to_lowercase()
}

/// The words of the title without numbers, because a counter goes up while the window is the same.
fn window(seen: &Observed) -> Option<Hash> {
    let is_number = |word: &String| word.chars().all(char::is_numeric);
    let words: Vec<String> = words(seen.window.as_ref()?).into_iter().filter(|word| !is_number(word)).collect();
    (!words.is_empty()).then(|| hash(&words))
}

fn hash(words: &[String]) -> Hash {
    short_hash(&words.join(" "))
}

/// The signs of a text without words.
fn signs(text: &str) -> Vec<char> {
    plain(text).chars().filter(|c| !c.is_whitespace()).collect()
}

fn hash_of_signs(signs: &[char]) -> Hash {
    short_hash(&signs.iter().collect::<String>())
}

/// The first and the last so many of them.
fn ends<T>(all: &[T], count: usize) -> impl Iterator<Item = &[T]> {
    let last = all.len().checked_sub(count).and_then(|start| all.get(start..));
    all.get(..count).into_iter().chain(last)
}

impl Trace {
    /// Nothing for a text that nobody can see.
    fn of(text: &str) -> Option<Self> {
        let start: String = text.chars().take(LONGEST).collect();
        let own = words(&plain(&start));
        if own.is_empty() {
            let signs = signs(&start);
            let all = hash_of_signs(&signs);
            return (!signs.is_empty()).then_some(Self::Short { words: 0, characters: signs.len(), all });
        }
        if own.len() < RUN {
            return Some(Self::Short { words: own.len(), characters: 0, all: hash(&own) });
        }
        let first = |count: usize| hash(own.get(..count).unwrap_or_default());
        Some(Self::Runs { runs: own.windows(RUN).map(hash).collect(), starts: [first(1), first(2)] })
    }

    fn is_in(&self, shown: &Shown) -> bool {
        let there = &shown.words;
        match self {
            Self::Runs { runs, starts } => {
                let is_start = !there.is_empty() && there.len() < RUN && starts.contains(&shown.all);
                is_start || shown.runs.iter().any(|run| runs.contains(run))
            }
            Self::Short { words: 0, characters, all } => {
                ends(&shown.signs, *characters).any(|end| hash_of_signs(end) == *all)
            }
            Self::Short { words, all, .. } => ends(there, *words).any(|end| hash(end) == *all),
            Self::Letters { field } => !shown.signs.is_empty() && field.is_none_or(|field| shown.name == field),
        }
    }
}

impl OwnText {
    fn add(&mut self, trace: Trace, seen: &Observed) {
        self.typed.push_back(Typed { app: app(&seen.at), window: window(seen), trace, may_be_sent: false });
        if self.typed.len() > MAX_TEXTS {
            self.typed.pop_front();
        }
    }

    pub(super) fn add_text(&mut self, text: &str, seen: &Observed) {
        if let Some(trace) = Trace::of(text) {
            self.add(trace, seen);
        }
    }

    /// A key put a letter into a field.
    pub(super) fn add_letter(&mut self, seen: &Observed) {
        let (here, title, label) = (app(&seen.at), window(seen), seen.at.label.trim());
        // A field that is called like what it holds has no name of its own.
        let has_a_name = !label.is_empty() && seen.value.as_deref().is_none_or(|value| value.trim() != label);
        let field = has_a_name.then(|| short_hash(&plain(&seen.at.label)));
        let is_known = |typed: &Typed| {
            let is_same_field = matches!(typed.trace, Trace::Letters { field: known } if known == field);
            is_same_field && !typed.may_be_sent && typed.app == here && typed.window == title
        };
        if !self.typed.iter().any(is_known) {
            self.add(Trace::Letters { field }, seen);
        }
    }

    /// A step that can have sent it is done. Another button may have done something else, so it is forgotten only when it
    /// is no longer in a field.
    pub(super) fn settle(&mut self, app: &str) {
        self.typed.iter_mut().filter(|typed| typed.app == app).for_each(|typed| typed.may_be_sent = true);
    }

    /// Some of it stands in this window, or may do so, because the window was not read.
    pub(super) fn may_wait_in(&mut self, seen: &Observed) -> bool {
        let (here, title) = (app(&seen.at), window(seen));
        if !self.typed.iter().any(|typed| typed.app == here) {
            return false;
        }
        let own = seen.value.iter().map(|value| (seen.at.label.as_str(), value.as_str()));
        let rows =
            seen.context.iter().chain(&seen.around).flatten().map(|(name, value)| (name.as_str(), value.as_str()));
        let listed: Vec<Shown> = rows.chain(own).map(|(name, text)| Shown::of(name, text)).collect();
        let was_read = !seen.incomplete && seen.context.as_ref().is_some_and(|context| !context.is_empty());
        let is_shown = |typed: &Typed| {
            let mut parts = listed.iter().filter(|shown| !(typed.may_be_sent && shown.is_running));
            parts.any(|shown| typed.trace.is_in(shown))
        };
        let is_here = |typed: &Typed| typed.window.is_none() || title.is_none() || typed.window == title;
        self.typed
            .retain(|typed| typed.app != here || !typed.may_be_sent || !was_read || !is_here(typed) || is_shown(typed));
        self.typed.iter().filter(|typed| typed.app == here).any(|typed| {
            // Letters can be anything, so only those of this window count.
            let may_be_it = is_here(typed) || !matches!(typed.trace, Trace::Letters { .. });
            (is_here(typed) && !was_read) || (may_be_it && is_shown(typed))
        })
    }
}
