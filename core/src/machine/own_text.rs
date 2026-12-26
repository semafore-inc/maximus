//! Text that Maximus typed and that may still wait to be sent. A button without a name next to it may send it.

use std::collections::VecDeque;

use crate::observed::{Observed, Place};
use crate::text::{plain, words};

const MAX_TEXTS: usize = 32;
/// So many words in a row are enough to find it again, because a field may change some, and a window may show only a part.
const RUN: usize = 3;
/// More of a long text is not needed to find it.
const LONGEST: usize = 2_000;

/// What was typed, and where. It is text of the person, so there is no `Debug`.
struct Typed {
    app: String,
    window: Option<String>,
    text: String,
}

#[derive(Default)]
pub(super) struct OwnText {
    typed: VecDeque<Typed>,
}

/// The bundle, or the name of an app that has none.
pub(super) fn app(place: &Place) -> String {
    place.bundle.as_ref().unwrap_or(&place.app).to_lowercase()
}

/// Any run of its words stands there. Of a text without words, all of it.
fn shows(shown: &str, text: &str) -> bool {
    let (there, own) = (words(&plain(shown)), words(&plain(text)));
    let run = own.len().min(RUN);
    if run == 0 {
        let bare = plain(text);
        return !bare.trim().is_empty() && plain(shown).contains(bare.trim());
    }
    let is_there = |part: &[String]| there.windows(run).any(|w| w == part);
    // What was cut off in the middle of a word is still the start of it.
    let is_start = there.len() < run && !there.is_empty() && own.starts_with(&there);
    is_start || own.windows(run).any(is_there)
}

impl OwnText {
    pub(super) fn add(&mut self, text: &str, seen: &Observed) {
        self.typed.push_back(Typed {
            app: app(&seen.at),
            window: seen.window.clone(),
            text: text.chars().take(LONGEST).collect(),
        });
        if self.typed.len() > MAX_TEXTS {
            self.typed.pop_front();
        }
    }

    /// A step with a consequence ran in this app, so what was typed there is no longer waiting.
    pub(super) fn settle(&mut self, app: &str) {
        self.typed.retain(|typed| typed.app != app);
    }

    /// Some of it stands in this window, or may do so, because the window was not read.
    pub(super) fn may_wait_in(&self, seen: &Observed) -> bool {
        let here = app(&seen.at);
        let listed = || seen.context.iter().chain(&seen.around).flatten().map(|(_, value)| value).chain(&seen.value);
        let was_read = !seen.incomplete && seen.context.as_ref().is_some_and(|context| !context.is_empty());
        let may_be_same = |window: &Option<String>| window.is_none() || seen.window.is_none() || *window == seen.window;
        self.typed
            .iter()
            .filter(|typed| typed.app == here)
            .any(|typed| listed().any(|shown| shows(shown, &typed.text)) || (!was_read && may_be_same(&typed.window)))
    }
}
