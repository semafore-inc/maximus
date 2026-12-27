//! What the person asked for. Every request has a number, its `ask`, and it is settled or not. Settled is final.
//!
//! The screen is sent, and steps run, only while a request is unsettled or the person is speaking.

use std::collections::{BTreeMap, BTreeSet};

/// Whoever speaks up while a step waits may want something else. The first words are at the server after about 0.6 s, in
/// noise after more than a second, and it takes the step back then. So the step waits for this long from the first sound,
/// and goes on if nothing came.
const VOICE_HOLD_MS: u64 = 1_500;

/// How the person asked.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Source {
    /// Its number went with the text.
    Typed,
    Speech,
    Resume,
}

#[derive(Clone, Debug)]
struct Ask {
    /// When the person had finished it, or when the connection came up after that. Not set while they still say it.
    said: Option<u64>,
    /// When the server had understood it to its end, as far as the app knows. That can be later than `said`.
    heard: Option<u64>,
    /// It broke off, and nobody heard how it would have gone on.
    is_cut: bool,
    answered: bool,
    source: Source,
    /// When it was made, or when the connection was lost after that.
    since: u64,
    /// The server on this connection gets all of it.
    carried: bool,
    /// The newest request whose end spared it, because the person was still saying it. 0 if there is none.
    spared: u64,
}

impl Ask {
    /// The end of the request `ask` left this one alone before, so hearing it again changes nothing.
    fn is_spared(&self, number: u64, ask: u64) -> bool {
        number < ask && ask <= self.spared
    }

    /// When it runs out of time.
    fn due(&self, wait: u64, silent: bool) -> Option<u64> {
        self.said.filter(|_| silent || !self.answered).map(|said| said.saturating_add(wait))
    }
}

#[derive(Clone, Debug, Default)]
pub(super) struct Asks {
    newest: u64,
    unsettled: BTreeMap<u64, Ask>,
    /// The request the person is still saying.
    speaking: Option<u64>,
    /// What they said before that, or last.
    said_last: Option<u64>,
    /// Words that do not show the screen, because they began while nobody seemed to be there to answer them.
    unseen: BTreeSet<u64>,
    /// The server finished that request already. It counts once the person has said it to the end.
    finished: Option<u64>,
}

impl Asks {
    pub(super) fn newest(&self) -> u64 {
        self.newest
    }

    pub(super) fn is_open(&self) -> bool {
        self.is_speaking() || !self.unsettled.is_empty()
    }

    /// Some of what is open may show the screen.
    pub(super) fn is_seen(&self) -> bool {
        self.unsettled.keys().chain(&self.speaking).any(|ask| !self.unseen.contains(ask))
    }

    /// The server took these words up, and so the ones before, which may show the screen from now on.
    pub(super) fn show(&mut self, ask: u64) {
        self.unseen.retain(|unseen| *unseen > ask);
    }

    pub(super) fn is_speaking(&self) -> bool {
        self.speaking.is_some()
    }

    /// The newest words after this step whose request is open, and until when the step waits for them. That the server
    /// answered is no reason to go on, because it also does so while it still thinks about them.
    pub(super) fn voice_after(&self, step: Option<u64>) -> Option<(u64, u64)> {
        let is_newer = |(number, ask): &(&u64, &Ask)| ask.source == Source::Speech && Some(**number) > step;
        let (number, ask) = self.unsettled.iter().rev().find(is_newer)?;
        Some((*number, ask.since.saturating_add(VOICE_HOLD_MS)))
    }

    /// The spoken words that a step came from, if they are still open, and when their end was there.
    pub(super) fn words_of(&self, step: Option<u64>) -> Option<Option<u64>> {
        let is_spoken = |(number, ask): &(&u64, &Ask)| ask.source == Source::Speech && Some(**number) <= step;
        self.unsettled.iter().rev().find(is_spoken).map(|(_, ask)| ask.heard)
    }

    /// The words that a step came from broke off, or others did and nothing whole was said since.
    pub(super) fn is_cut_short(&self, step: Option<u64>) -> bool {
        let is_over =
            |(number, ask): &(&u64, &Ask)| ask.source == Source::Speech && Some(**number) <= step && ask.said.is_some();
        self.unsettled.iter().rev().find(is_over).is_some_and(|(_, ask)| ask.is_cut)
    }

    /// How the speech that ended last did end. `is_cut`: nobody heard it.
    pub(super) fn complete(&mut self, now: u64, is_cut: bool) {
        if let Some(ask) = self.said_last.and_then(|ask| self.unsettled.get_mut(&ask)) {
            ask.is_cut |= is_cut;
            ask.heard.get_or_insert(now);
        }
    }

    pub(super) fn is_unsettled(&self, ask: Option<u64>) -> bool {
        ask.is_some_and(|ask| self.unsettled.contains_key(&ask))
    }

    /// One of the requests up to this one is still open.
    pub(super) fn has_unsettled_up_to(&self, ask: u64) -> bool {
        self.unsettled.range(..=ask).next().is_some()
    }

    /// The server finished it, although the person is still saying it.
    pub(super) fn is_finished(&self, ask: Option<u64>) -> bool {
        self.finished.is_some() && ask <= self.finished
    }

    /// A step may wait, be asked about or run only while this holds for its request.
    pub(super) fn allows_steps(&self, ask: Option<u64>) -> bool {
        self.is_unsettled(ask) && !self.is_finished(ask)
    }

    /// The person was given this number at some time.
    pub(super) fn was_made(&self, ask: u64) -> bool {
        (1..=self.newest).contains(&ask)
    }

    /// What was spoken, or came from `resume`, and is still wanted.
    pub(super) fn not_typed(&self) -> impl Iterator<Item = (u64, Source)> {
        self.unsettled.iter().map(|(number, ask)| (*number, ask.source)).filter(|(_, source)| *source != Source::Typed)
    }

    pub(super) fn has_typed(&self) -> bool {
        self.unsettled.values().any(|ask| ask.source == Source::Typed)
    }

    fn add(&mut self, ask: Ask) {
        self.newest = self.newest.saturating_add(1);
        self.unsettled.insert(self.newest, ask);
    }

    /// Text reaches the server in full, now or on the next connection.
    pub(super) fn typed(&mut self, now: u64) {
        self.add(Ask {
            said: Some(now),
            heard: Some(now),
            is_cut: false,
            answered: false,
            source: Source::Typed,
            since: now,
            carried: true,
            spared: 0,
        });
    }

    /// The person gave the computer back, which is a request to go on.
    pub(super) fn resumed(&mut self, now: u64, carried: bool) {
        self.add(Ask {
            said: Some(now),
            heard: Some(now),
            is_cut: false,
            answered: false,
            source: Source::Resume,
            since: now,
            carried,
            spared: 0,
        });
    }

    /// The person started to speak. Whatever they were saying before is complete.
    pub(super) fn start_speaking(&mut self, now: u64, carried: bool, seen: bool) {
        self.add(Ask {
            said: None,
            heard: None,
            is_cut: false,
            answered: false,
            source: Source::Speech,
            since: now,
            carried,
            spared: 0,
        });
        self.stop_speaking(now, false);
        self.speaking = Some(self.newest);
        // Only what is still open counts.
        self.unseen.retain(|ask| self.unsettled.contains_key(ask));
        if !seen {
            self.unseen.insert(self.newest);
        }
    }

    /// `is_unsure`: whether the end was understood is not known yet, and [`Asks::complete`] follows.
    pub(super) fn stop_speaking(&mut self, now: u64, is_unsure: bool) {
        if let Some(words) = self.speaking.take() {
            self.said_last = Some(words);
            if let Some(ask) = self.unsettled.get_mut(&words) {
                ask.said = Some(now);
                ask.heard = (!is_unsure).then_some(now);
            }
        }
        self.settle_finished();
    }

    fn settle_finished(&mut self) {
        if let Some(finished) = self.finished.take() {
            self.settle_up_to(finished);
        }
    }

    /// The server reacted to this one, and so to the ones before.
    pub(super) fn answer(&mut self, ask: u64) {
        self.unsettled.range_mut(..=ask).for_each(|(_, ask)| ask.answered = true);
    }

    pub(super) fn settle(&mut self, ask: u64) {
        self.unsettled.remove(&ask);
    }

    /// Words of an earlier request that the person is still saying are spared. What the server did for them is over, so
    /// they need an answer of their own.
    fn settle_up_to(&mut self, ask: u64) {
        if let Some(speaking) = self.speaking.filter(|speaking| *speaking < ask)
            && let Some(words) = self.unsettled.get_mut(&speaking).filter(|words| words.spared < ask)
        {
            words.spared = ask;
            words.answered = false;
        }
        self.unsettled.retain(|number, other| *number > ask || other.is_spared(*number, ask));
    }

    /// The end of the request `ask` ends the steps of this one, unless they came after the same news.
    pub(super) fn is_covered(&self, step: Option<u64>, ask: u64) -> bool {
        let is_spared = |number: u64| self.unsettled.get(&number).is_some_and(|other| other.is_spared(number, ask));
        step.is_none_or(|number| number <= ask && !is_spared(number))
    }

    /// Settles this one and every earlier one that is finished, or waits until the person has said this one to the end.
    pub(super) fn finish(&mut self, ask: u64) {
        if self.speaking == Some(ask) {
            self.finished = Some(ask);
        } else {
            self.settle_up_to(ask);
        }
    }

    /// The work goes on after all.
    pub(super) fn forget_finish(&mut self) {
        self.finished = None;
    }

    /// Settles what got no answer in time. From a server that went silent, an earlier answer does not count.
    pub(super) fn settle_overdue(&mut self, now: u64, wait: u64, silent: bool) {
        self.unsettled.retain(|_, ask| ask.due(wait, silent).is_none_or(|due| due > now));
    }

    pub(super) fn next_due(&self, wait: u64, silent: bool) -> Option<u64> {
        self.unsettled.values().filter_map(|ask| ask.due(wait, silent)).min()
    }

    pub(super) fn settle_all(&mut self) {
        self.lose(|_| true);
    }

    /// Settles what a server that remembers nothing cannot know.
    pub(super) fn settle_not_carried(&mut self) {
        self.lose(|ask| !ask.carried);
    }

    /// Settles what has waited too long for a connection.
    pub(super) fn settle_older(&mut self, now: u64, limit: u64) {
        self.lose(|ask| now.saturating_sub(ask.since) > limit);
    }

    /// Words that were under way are lost too, so they no longer count as speech.
    fn lose(&mut self, is_lost: impl Fn(&Ask) -> bool) {
        self.unsettled.retain(|_, ask| !is_lost(ask));
        if self.is_speaking() && !self.is_unsettled(self.speaking) {
            self.speaking = None;
            self.settle_finished();
        }
    }

    pub(super) fn disconnect(&mut self, now: u64) {
        for ask in self.unsettled.values_mut() {
            ask.since = now;
            ask.carried = false;
        }
    }

    /// A new connection gives the server its full time to answer.
    pub(super) fn wait_again(&mut self, now: u64) {
        self.unsettled.values_mut().filter_map(|ask| ask.said.as_mut()).for_each(|said| *said = now);
    }
}
