//! What the person asked for. Every request has a number, its `ask`, and it is settled or not. Settled is final.
//!
//! The screen is sent, and steps run, only while a request is unsettled or the person is speaking.

use std::collections::BTreeMap;

#[derive(Clone, Debug)]
struct Ask {
    /// It is settled then, unless the server answers first. Not set while the person is still saying it.
    due: Option<u64>,
    answered: bool,
    /// When it was made, or when the connection was lost after that.
    since: u64,
    /// The server on this connection gets all of it.
    carried: bool,
}

#[derive(Clone, Debug, Default)]
pub(super) struct Asks {
    newest: u64,
    unsettled: BTreeMap<u64, Ask>,
    /// The request the person is still saying.
    speaking: Option<u64>,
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

    pub(super) fn is_speaking(&self) -> bool {
        self.speaking.is_some()
    }

    pub(super) fn is_unsettled(&self, ask: Option<u64>) -> bool {
        ask.is_some_and(|ask| self.unsettled.contains_key(&ask))
    }

    /// The server finished it, although the person is still saying it.
    pub(super) fn is_finished(&self, ask: Option<u64>) -> bool {
        self.finished.is_some() && ask <= self.finished
    }

    /// A step may wait, be asked about or run only while this holds for its request.
    pub(super) fn allows_steps(&self, ask: Option<u64>) -> bool {
        self.is_unsettled(ask) && !self.is_finished(ask)
    }

    fn add(&mut self, due: Option<u64>, since: u64, carried: bool) {
        self.newest = self.newest.saturating_add(1);
        self.unsettled.insert(self.newest, Ask { due, answered: false, since, carried });
    }

    /// The person asked for something that is complete.
    pub(super) fn ask(&mut self, now: u64, wait: u64, carried: bool) {
        self.add(Some(now.saturating_add(wait)), now, carried);
    }

    /// The person started to speak. Whatever they were saying before is complete.
    pub(super) fn start_speaking(&mut self, now: u64, wait: u64, carried: bool) {
        self.add(None, now, carried);
        self.stop_speaking(now, wait);
        self.speaking = Some(self.newest);
    }

    pub(super) fn stop_speaking(&mut self, now: u64, wait: u64) {
        if let Some(said) = self.speaking.take().and_then(|ask| self.unsettled.get_mut(&ask))
            && !said.answered
        {
            said.due = Some(now.saturating_add(wait));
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
        for (_, answered) in self.unsettled.range_mut(..=ask) {
            answered.answered = true;
            answered.due = None;
        }
    }

    pub(super) fn settle(&mut self, ask: u64) {
        self.unsettled.remove(&ask);
    }

    fn settle_up_to(&mut self, ask: u64) {
        self.unsettled.retain(|other, _| *other > ask);
    }

    /// Settles this one and every earlier one, or waits until the person has said it to the end.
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

    pub(super) fn settle_unanswered(&mut self, now: u64) {
        self.unsettled.retain(|_, ask| ask.due.is_none_or(|due| due > now));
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
    pub(super) fn wait_again(&mut self, now: u64, wait: u64) {
        for due in self.unsettled.values_mut().filter_map(|ask| ask.due.as_mut()) {
            *due = now.saturating_add(wait);
        }
    }

    pub(super) fn next_due(&self) -> Option<u64> {
        self.unsettled.values().filter_map(|ask| ask.due).min()
    }
}
