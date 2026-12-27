//! Whether the person's sentences were heard to their end. The word that is missing may have been "don't".

/// How long a message waits for the app to find that out, once the speech is over.
const KNOWN_AFTER_MS: u64 = 1_500;

/// What the app says of the end of a sentence.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum End {
    Whole,
    Cut,
    /// It does not know yet, and says so later.
    Unsure,
}

#[derive(Clone, Copy, Debug)]
struct Unsure {
    until: u64,
    /// What was cut off before that.
    before: Option<u64>,
}

#[derive(Clone, Debug, Default)]
pub(super) struct Ends {
    /// The newest request whose speech broke off, as far as anybody knows.
    cut: Option<u64>,
    /// That is only a guess so far.
    unsure: Option<Unsure>,
    /// The request whose speech ended last.
    last: Option<u64>,
}

impl Ends {
    pub(super) fn ended(&mut self, ask: u64, end: End, now: u64) {
        let unsure = Unsure { until: now.saturating_add(KNOWN_AFTER_MS), before: self.cut };
        self.unsure = (end == End::Unsure).then_some(unsure);
        self.last = Some(ask);
        if end != End::Whole {
            self.cut = Some(ask);
        }
    }

    /// What the app has found out about the speech that ended last. Somebody may speak again by now.
    pub(super) fn found_out(&mut self, is_cut: bool) {
        match self.unsure.take() {
            Some(unsure) if !is_cut => self.cut = unsure.before,
            _ if is_cut => self.cut = self.last.max(self.cut),
            _ => {}
        }
    }

    pub(super) fn cut(&self) -> Option<u64> {
        self.cut
    }

    /// When nobody waits for the app any more, if it is still to say how that speech ended.
    pub(super) fn known_at(&self) -> Option<u64> {
        self.unsure.map(|unsure| unsure.until)
    }
}
