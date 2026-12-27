//! Moves the queue on, one input action at a time.

use std::collections::VecDeque;

use super::asks::Asks;
use super::own_text;
use super::report::Known;
use super::sent;
use super::{
    CHECK_LIMIT_MS, Core, Ending, Item, LET_GO_LIMIT_MS, MAX_SENT, MAX_TURNED_BACK, MAX_UNCERTAIN, MOST_TURNED_BACK,
    PERFORM_LIMIT_MS,
};
use super::{LONGEST_HOLD_MS, LONGEST_NEWER_WORDS_MS, NEWER_WORDS_MS};
use super::{PERFORM_LIMIT_PER_CHAR_MS, READY, Running, Stage, TaskState, TurnedBack};
use crate::action::{Action, Kind};
use crate::approval::{self, Approval};
use crate::controls;
use crate::effect;
use crate::observed::Observed;
use crate::requested::Requested;
use crate::safety::{Level, Verdict, judge, may_be_sent_later, may_send, presses_without_a_name, types_a_letter};

impl Core {
    pub(super) fn advance(&mut self) {
        if !self.online {
            return;
        }
        self.expire();
        self.follow_the_person();
        self.hold_for_a_voice();
        self.check_first();
    }

    /// Ends whatever ran out of time.
    pub(super) fn expire(&mut self) {
        if !self.online {
            return;
        }
        self.settle_overdue();
        self.expire_live_view();
        self.drop_settled("server_silent");
        if let Some(running) = self.running.take_if(|r| r.until <= self.now) {
            self.out.push(effect::release_all());
            self.finish_running(running, Ending::Unknown, "no_answer", None);
        }
        match self.queue.front().map(|item| &item.stage) {
            Some(Stage::Checking { until, void: true }) if *until <= self.now => self.set_stage(READY),
            Some(Stage::Checking { until, .. }) if *until <= self.now => {
                self.finish_first(Ending::Failed, "target_not_read");
            }
            _ => {}
        }
    }

    /// The server gave no sign of life for so long that earlier answers no longer count.
    pub(super) fn is_silent(&self) -> bool {
        self.silent_ms >= self.settings.request_idle_ms
    }

    /// However much the person says or does, the screen is not sent for longer than this to a server that says nothing.
    pub(super) fn longest_silence(&self) -> u64 {
        self.settings.request_idle_ms.saturating_add(self.settings.request_wait_ms)
    }

    /// Settles whatever the server should have reacted to by now.
    pub(super) fn settle_overdue(&mut self) {
        let was_open = self.asks.is_open();
        // A noise often gets no answer either, but whoever typed is waiting for one.
        let is_missed = self.is_silent() || self.asks.has_typed();
        if self.silent_ms >= self.longest_silence() {
            self.asks.settle_all();
        } else {
            self.asks.settle_overdue(self.now, self.settings.request_wait_ms, self.is_silent());
        }
        self.ask_again |= was_open && is_missed && !self.asks.is_open();
    }

    /// Notices that the person paused, or that they took over while there is work.
    fn follow_the_person(&mut self) {
        let Some(last) = self.last_input else { return };
        if self.now >= last.saturating_add(self.settings.resume_after_ms) {
            self.last_input = None;
            self.end_takeover();
        } else if !self.takeover_sent && self.has_work() {
            self.takeover_sent = true;
            self.control("takeover");
        }
    }

    /// What the person asked for shows the screen, once there is a connection. After a long silence, words alone do not,
    /// because a noise can sound like speech, and nobody may be there to answer it.
    pub(super) fn shows_screen(&self) -> bool {
        self.asks.is_seen()
    }

    /// The screen is sent for a request.
    pub(super) fn shows_request(&self) -> bool {
        self.online && !self.live.is_blocked() && self.shows_screen()
    }

    /// A server that is there reports at least every 20 seconds, also while it waits for the person. If it is known to be
    /// away, and does not get the screen, it has nothing to be silent about.
    pub(super) fn silence_counts(&self) -> bool {
        self.online && self.asks.is_open() && (self.shows_screen() || !self.unreachable)
    }

    /// The approval on the screen.
    pub(super) fn question(&self) -> Option<&Approval> {
        self.queue.front()?.question()
    }

    pub(super) fn has_steps(&self) -> bool {
        self.running.is_some() || !self.queue.is_empty()
    }

    pub(super) fn has_work(&self) -> bool {
        self.has_steps() || self.task.as_ref().is_some_and(|t| t.state == TaskState::Working)
    }

    /// Has the first action's target read, when it is due and nothing else is under way.
    fn check_first(&mut self) {
        let Some(item) = self.queue.front() else { return };
        let Stage::Waiting { until, for_silence } = item.stage else { return };
        let not_yet = until > self.now
            || (for_silence && self.asks.is_speaking())
            || self.held_by_voice().is_some()
            || self.held_by_newer_words().is_some()
            || self.last_input.is_some();
        if not_yet || self.running.is_some() {
            return;
        }
        self.checks = self.checks.saturating_add(1);
        self.out.push(effect::check_target(&item.action, self.checks));
        self.set_stage(Stage::Checking { until: self.now.saturating_add(CHECK_LIMIT_MS), void: false });
    }

    /// Notes since when nothing but a new voice holds the first step.
    fn hold_for_a_voice(&mut self) {
        if self.running.is_some() || self.last_input.is_some() || self.held_by_voice().is_none() {
            return;
        }
        let Some(item) = self.queue.front_mut() else { return };
        match &mut item.stage {
            Stage::Waiting { until, .. } if *until > self.now => return,
            // The app may have looked before they spoke, and take a long time to answer.
            Stage::Checking { void, .. } => *void = true,
            _ => {}
        }
        item.voice_since.get_or_insert(self.now);
    }

    /// Until when the first step waits, because the person spoke up after it was asked for, and the server may not have
    /// heard yet what they want. If they were asked about it, their words may be the answer, which has rules of its own.
    pub(super) fn held_by_voice(&self) -> Option<u64> {
        let item = self.queue.front().filter(|item| item.asked.is_none())?;
        let (words, until) = self.asks.voice_after(item.action.ask)?;
        // A step for those words shows that the server has heard them, and still wants this one before.
        let is_known = self.queue.iter().any(|later| later.action.ask >= Some(words));
        let longest = item.voice_since.map_or(u64::MAX, |since| since.saturating_add(LONGEST_HOLD_MS));
        Some(until.min(longest)).filter(|until| *until > self.now && !is_known)
    }

    /// Until when a message that was asked for waits, because the person has said or typed something since. It may be a "no,
    /// wait", so the server has to say first what became of it. It also waits for news of whether a sentence was heard to its
    /// end. After that time, the person is asked.
    pub(super) fn held_by_newer_words(&self) -> Option<u64> {
        let item = self.queue.front().filter(|item| item.asked.is_none())?;
        // An app that cannot protect a message has every one asked about, so there is nothing to wait for.
        let requested = item.action.requested.as_ref().filter(|_| self.protects_messages)?;
        let longest = item.arrived.saturating_add(LONGEST_NEWER_WORDS_MS);
        let answered = self.asks.said_after(item.heard).map(|said| said.saturating_add(NEWER_WORDS_MS));
        // The app may still find out whether their words were heard to the end.
        let known = self.ends.known_at().filter(|_| self.is_cut_off(item.action.ask, requested));
        answered.max(known).map(|until| until.min(longest)).filter(|until| *until > self.now)
    }

    pub(super) fn set_stage(&mut self, stage: Stage) {
        if let Some(item) = self.queue.front_mut() {
            item.stage = stage;
        }
    }

    /// Applies the safety rules to the first action, now that its real control is known.
    pub(super) fn decide(&mut self, seen: Observed) {
        if self.held_by_voice().is_some() || self.held_by_newer_words().is_some() {
            return self.set_stage(READY); // its control is read again after that
        }
        let Some(item) = self.queue.front_mut() else { return };
        if seen.has_bad_element() {
            return self.finish_first(Ending::Refused, "bad_element");
        }
        let is_opened = |(app, frame): &(String, u64)| {
            item.action.frame <= *frame && seen.front.as_ref().is_some_and(|front| front.eq_ignore_ascii_case(app))
        };
        let is_open_app = matches!(item.action.kind, Kind::OpenApp { .. });
        let came_forward = !is_open_app && item.pictured.as_ref().is_some_and(|app| seen.is_in_another_app_than(app));
        let is_expected = self.opened.as_ref().is_some_and(is_opened);
        // A yes is for the control, and not for how the spot looks.
        let insists = item.insists.as_ref().is_some_and(|before| self.now < before.until && before.is_same(&seen));
        let alike = || self.all_turned_back.iter().filter(|before| before.is_like(&item.action, &seen));
        let has_tried = alike().count() >= MOST_TURNED_BACK;
        let has_moved = item.action.spot().is_some() && seen.moved && item.asked.is_none() && !insists && !has_tried;
        // An app may call a real field a button.
        let types_again = has_tried || alike().any(|before| before.is_named_like(&seen));
        let verdict = match judge(&item.action, &seen) {
            Verdict::TakesNoText(level) if types_again => Verdict::Level(level),
            verdict => verdict,
        };
        let level = match verdict {
            Verdict::Refuse(reason) => return self.finish_first(Ending::Refused, reason),
            Verdict::Changed(check) => return self.finish_changed(&seen, check),
            Verdict::TakesNoText(_) => {
                let turned_back = TurnedBack::new(&item.action, &seen, self.now);
                self.remember_turned_back(turned_back);
                return self.finish_changed(&seen, "no_text");
            }
            Verdict::Stale(reason) => {
                let known = Known::of(&item.action, &seen);
                return self.finish_first_with(Ending::Stale, reason, &known);
            }
            Verdict::Fail(reason) => return self.finish_first(Ending::Failed, reason),
            // It would land in an app that came forward since, and not where the server saw it.
            Verdict::Level(_) if came_forward && !is_expected => return self.finish_first(Ending::Stale, "other_app"),
            Verdict::Level(_) if has_moved => {
                let turned_back = TurnedBack::new(&item.action, &seen, self.now);
                self.turned_back = Some(turned_back.clone());
                self.remember_turned_back(turned_back);
                return self.finish_first(Ending::Stale, "screen_moved");
            }
            Verdict::Level(_) if presses_without_a_name(&item.action, &seen.at) && self.own_text.may_wait_in(&seen) => {
                Level::Consequential
            }
            Verdict::Level(level) => level,
        };
        // The person said no to just this. That it needs no question any more does not make it a yes.
        if is_denied(&self.denied, &item.action, &seen) {
            return self.finish_first(Ending::Denied, "already_denied");
        }
        let from_partial = item.action.from_partial;
        if item.approved.take().is_some_and(|approved| approved == approval::digest(&item.action, &seen)) {
            let texts = std::mem::take(&mut item.texts);
            self.sent.answered(self.asks.newest(), texts);
            return self.start(&seen, level);
        }
        if item.asked.is_some() && level != Level::Consequential {
            // The person was shown something else, and did not agree to this.
            return self.finish_changed(&seen, "question");
        }
        if level == Level::Consequential {
            return match (from_partial, self.asks.is_speaking()) {
                (true, _) => self.finish_first(Ending::Stale, "unfinished_speech"),
                (false, true) => self.set_stage(Stage::Waiting { until: 0, for_silence: true }),
                (false, false) => match self.may_go_out(&seen) {
                    Ok(()) => self.start(&seen, level),
                    Err(reason) => self.ask(&seen, reason),
                },
            };
        }
        let clear = level == Level::Navigate && item.action.clause_clear;
        let until = item.arrived.saturating_add(self.settings.edit_wait_ms);
        if (from_partial || self.asks.is_speaking()) && !clear && self.now < until {
            self.set_stage(Stage::Waiting { until, for_silence: false });
        } else {
            self.start(&seen, level);
        }
    }

    /// The first action sends a message that the person asked for, and the screen shows just that. Each one goes out once
    /// for a request, so a server that tries again has to ask. An error says why it asks.
    fn may_go_out(&mut self, seen: &Observed) -> Result<(), Option<&'static str>> {
        let Some(Item { action, asked, heard, .. }) = self.queue.front() else { return Err(None) };
        let requested = action.requested.as_ref().ok_or(None)?;
        if !self.protects_messages {
            return Err(Some("abilities"));
        }
        if self.is_cut_off(action.ask, requested) {
            return Err(Some("unfinished"));
        }
        if self.asks.has_unread_after(*heard) {
            return Err(Some("newer_words"));
        }
        requested.check(action, seen).map_err(Some)?;
        if !self.has_unheard && !requested.is_named_in(&self.typed_after(0)) {
            return Err(Some("request"));
        }
        let newest = self.asks.newest();
        // The core hears no spoken words, so only typed ones can show that the person asked for the same message again.
        let went_out = self.sent.last(requested).is_some_and(|ask| !requested.is_all_in(&self.typed_after(ask)))
            || self.sent.count(newest) >= MAX_SENT;
        if went_out || asked.is_some() || self.uncertain.contains(&approval::likeness(action, seen)) {
            return Err(Some("again"));
        }
        let requested = requested.clone();
        self.sent.goes_out(newest, &requested);
        Ok(())
    }

    /// The words that the person typed after this request.
    fn typed_after(&self, ask: u64) -> Vec<String> {
        self.typed.iter().filter(|(typed, _)| *typed > ask).map(|(_, word)| word.clone()).collect()
    }

    /// Nobody heard how the request ended, and it may have been a "don't". A newer one does not help while that one is open,
    /// because it may be a noise, unless its typed words ask for this message.
    fn is_cut_off(&self, ask: Option<u64>, requested: &Requested) -> bool {
        self.ends.cut().is_some_and(|cut| {
            let is_new = || requested.is_all_in(&self.typed_after(cut));
            ask <= Some(cut) || (self.asks.has_unsettled_up_to(cut) && !is_new())
        })
    }

    /// `not_as_requested` says why a message that the server calls asked for needs a question.
    fn ask(&mut self, seen: &Observed, not_as_requested: Option<&str>) {
        let Some(item) = self.queue.front_mut() else { return };
        // They just wrote something that the server has not taken up. It may correct this step, and the Return that sent
        // it must not say yes.
        if let Some(until) = self.anew.filter(|until| self.now < *until) {
            (item.held, item.stage) = (true, Stage::Waiting { until, for_silence: false });
            return;
        }
        if let Some(reason) = seen.reason_not_to_ask(matches!(item.action.kind, Kind::Drag { .. })) {
            return self.finish_first(Ending::Refused, reason);
        }
        self.approvals = self.approvals.saturating_add(1);
        let approval = Approval::new(self.approvals, &item.action, seen);
        let may_repeat = self.uncertain.contains(&approval::likeness(&item.action, seen));
        self.out.push(approval.show(&item.action, seen, may_repeat, not_as_requested));
        item.texts = sent::texts(&item.action, seen);
        item.asked = Some(approval);
        item.stage = Stage::Asking;
    }

    fn remember_turned_back(&mut self, turned_back: TurnedBack) {
        self.all_turned_back.push_back(turned_back);
        if self.all_turned_back.len() > MAX_TURNED_BACK {
            self.all_turned_back.pop_front();
        }
    }

    /// The only place that lets an action reach the computer.
    fn start(&mut self, seen: &Observed, level: Level) {
        let Some(item) = self.queue.pop_front() else { return };
        let characters = match &item.action.kind {
            Kind::Type { text, .. } => u64::try_from(text.chars().count()).unwrap_or(u64::MAX),
            _ => 0,
        };
        let limit = PERFORM_LIMIT_MS.saturating_add(characters.saturating_mul(PERFORM_LIMIT_PER_CHAR_MS));
        self.out.push(effect::perform(&item.action, seen));
        if let Some(spot) = item.action.spot() {
            // It ran, so the next step there is compared with the screen again.
            self.all_turned_back.retain(|before| !before.is_near(Some(spot)));
        }
        let is_serious = level == Level::Consequential;
        let settles = is_serious && may_send(&item.action, &seen.at);
        if may_be_sent_later(seen) && !settles {
            match &item.action.kind {
                Kind::Type { text, .. } => self.own_text.add_text(text, seen),
                _ if types_a_letter(&item.action, &seen.at) => self.own_text.add_letter(seen),
                _ => {}
            }
        }
        if let (Kind::OpenApp { .. }, Some(bundle)) = (&item.action.kind, &seen.at.bundle) {
            self.opened = Some((bundle.clone(), self.frames.values().max().copied().unwrap_or_default()));
        }
        self.running = Some(Running {
            until: self.now.saturating_add(limit),
            interrupted: false,
            outdated: false,
            settles: settles.then(|| own_text::app(&seen.at)),
            likeness: is_serious.then(|| approval::likeness(&item.action, seen)),
            known: Known { serious: Some(is_serious), ..Known::of(&item.action, seen) },
            action: item.action,
        });
    }

    /// `frame` is the last picture before the action ended, if the app said which one.
    pub(super) fn finish_running(&mut self, running: Running, ending: Ending, reason: &str, frame: Option<u64>) {
        if let Some(app) = running.settles.as_ref().filter(|_| ending == Ending::Done) {
            self.own_text.settle(app);
        }
        if ending == Ending::Unknown {
            self.remember_uncertain(running.likeness);
        } else if let Some(likeness) = running.likeness {
            self.uncertain.retain(|u| *u != likeness);
        }
        self.settle_with(&running.action.id, ending, reason, &Known { frame, ..running.known });
        if !running.outdated {
            self.stop_after_a_miss(ending);
        }
    }

    pub(super) fn remember_uncertain(&mut self, likeness: Option<String>) {
        self.uncertain.extend(likeness);
        while self.uncertain.len() > MAX_UNCERTAIN {
            self.uncertain.pop_front();
        }
    }

    /// Ends the first action without running it.
    pub(super) fn finish_first(&mut self, ending: Ending, reason: &str) {
        self.finish_first_with(ending, reason, &Known::default());
    }

    /// The control is not the one that was meant. It may be named, because nothing off limits gets this far.
    /// `check` says how that was found out.
    fn finish_changed(&mut self, seen: &Observed, check: &'static str) {
        let Some(item) = self.queue.front() else { return };
        let known =
            Known { target: Some(controls::named(&seen.at)), check: Some(check), ..Known::of(&item.action, seen) };
        self.finish_first_with(Ending::Stale, "target_changed", &known);
    }

    fn finish_first_with(&mut self, ending: Ending, reason: &str, known: &Known) {
        let Some(item) = self.queue.pop_front() else { return };
        if let Some(approval) = item.question() {
            self.out.push(effect::approval_hide(&approval.name));
        }
        self.settle_with(&item.action.id, ending, reason, known);
        self.stop_after_a_miss(ending);
    }

    /// Later steps were planned on the idea that this one worked.
    fn stop_after_a_miss(&mut self, ending: Ending) {
        if ending != Ending::Done {
            self.cancel_waiting("earlier_step_did_not_finish");
        }
    }

    /// Lets go of whatever is under way. What it did so far is no longer certain.
    pub(super) fn interrupt_running(&mut self) {
        if let Some(running) = self.running.as_mut().filter(|r| !r.interrupted) {
            running.interrupted = true;
            running.until = running.until.min(self.now.saturating_add(LET_GO_LIMIT_MS));
            self.out.push(effect::release_all());
        }
    }

    /// Ends everything that was planned so far, whether it waits or runs.
    pub(super) fn drop_work(&mut self, reason: &str) {
        self.interrupt_running();
        if let Some(running) = &mut self.running {
            running.outdated = true;
        }
        self.cancel_waiting(reason);
    }

    /// Ends every step whose request is settled. Called whenever one may have been.
    pub(super) fn drop_settled(&mut self, reason: &str) {
        if !self.asks.is_open()
            && let Some(task) = &mut self.task
        {
            task.state = TaskState::Finished;
        }
        self.drop_steps(|asks, action| !asks.allows_steps(action.ask), reason);
    }

    /// Ends these steps, whether they wait or run. The others go on.
    pub(super) fn drop_steps(&mut self, is_over: impl Fn(&Asks, &Action) -> bool, reason: &str) {
        if self.running.as_ref().is_some_and(|r| is_over(&self.asks, &r.action)) {
            self.interrupt_running();
            self.running.iter_mut().for_each(|r| r.outdated = true);
        }
        self.cancel(is_over, reason);
    }

    pub(super) fn cancel_waiting(&mut self, reason: &str) {
        self.cancel(|_, _| true, reason);
    }

    fn cancel(&mut self, is_over: impl Fn(&Asks, &Action) -> bool, reason: &str) {
        let asks = &self.asks;
        let (over, rest) = std::mem::take(&mut self.queue).into_iter().partition(|item| is_over(asks, &item.action));
        self.queue = rest;
        let over: VecDeque<Item> = over;
        for item in over {
            if let Some(approval) = item.question() {
                self.out.push(effect::approval_hide(&approval.name));
            }
            self.settle(&item.action.id, Ending::Cancelled, reason);
        }
    }
}

/// The person said no to what an approval for this would show.
fn is_denied(denied: &VecDeque<(u64, String)>, action: &Action, seen: &Observed) -> bool {
    !denied.is_empty() && {
        let shown = approval::shown(action, seen);
        denied.iter().any(|(_, no)| *no == shown)
    }
}
