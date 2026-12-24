//! Moves the queue on, one input action at a time.

use super::{CHECK_LIMIT_MS, Core, Ending, MAX_UNCERTAIN, PERFORM_LIMIT_MS, PERFORM_LIMIT_PER_CHAR_MS, READY};
use super::{Running, Stage, TaskState};
use crate::action::Kind;
use crate::approval::{self, Approval};
use crate::effect;
use crate::observed::Observed;
use crate::safety::{Level, Verdict, judge};

/// What to do with the first action in the queue.
enum Next {
    Nothing,
    Forget,
    CheckAgain,
    Check,
    Open,
}

impl Core {
    pub(super) fn advance(&mut self) {
        if !self.online {
            return;
        }
        if !self.speaking && self.answer_due.is_some_and(|due| due <= self.now) {
            self.close_request("request_unanswered");
        }
        self.follow_the_person();
        if self.silence_counts() && self.silent_ms >= self.settings.request_idle_ms {
            self.close_request("server_silent");
        }
        while self.step() {}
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

    /// A request is open and the server has no reason to be silent.
    pub(super) fn silence_counts(&self) -> bool {
        let kept_waiting = self.speaking || self.takeover_sent || self.question().is_some();
        self.online && self.asked && !kept_waiting
    }

    /// The approval on the screen.
    pub(super) fn question(&self) -> Option<&Approval> {
        match &self.queue.front()?.stage {
            Stage::Asking { approval } => Some(approval),
            _ => None,
        }
    }

    pub(super) fn has_work(&self) -> bool {
        let working = self.task.as_ref().is_some_and(|t| t.state == TaskState::Working);
        working || self.running.is_some() || !self.queue.is_empty()
    }

    /// Returns true when there may be more to do at once.
    fn step(&mut self) -> bool {
        if let Some(running) = self.running.take_if(|r| r.until <= self.now) {
            self.out.push(effect::release_all());
            self.finish_running(running, Ending::Unknown, "no_answer");
            return true;
        }
        if self.running.is_some() {
            return false;
        }
        let next = self.next_for_first();
        let until = self.now.saturating_add(CHECK_LIMIT_MS);
        match next {
            Next::Nothing => return false,
            Next::Forget => self.finish_first(Ending::Failed, "target_not_read"),
            Next::Open => self.decide(Observed::default()),
            Next::CheckAgain => self.set_stage(READY),
            Next::Check => {
                self.checks = self.checks.saturating_add(1);
                let number = self.checks;
                self.out.extend(self.queue.front().map(|item| effect::check_target(&item.action, number)));
                self.set_stage(Stage::Checking { until, void: false });
            }
        }
        true
    }

    fn next_for_first(&self) -> Next {
        let Some(item) = self.queue.front() else { return Next::Nothing };
        match &item.stage {
            Stage::Checking { until, void, .. } if *until <= self.now => {
                if *void {
                    Next::CheckAgain
                } else {
                    Next::Forget
                }
            }
            Stage::Checking { .. } | Stage::Asking { .. } => Next::Nothing,
            Stage::Waiting { until, for_silence } => {
                let not_yet = *until > self.now || (*for_silence && self.speaking) || self.last_input.is_some();
                match item.action.kind {
                    _ if not_yet => Next::Nothing,
                    Kind::OpenApp { .. } => Next::Open,
                    _ => Next::Check,
                }
            }
        }
    }

    pub(super) fn set_stage(&mut self, stage: Stage) {
        if let Some(item) = self.queue.front_mut() {
            item.stage = stage;
        }
    }

    /// Applies the safety rules to the first action, now that its real control is known.
    pub(super) fn decide(&mut self, seen: Observed) {
        let Some(item) = self.queue.front_mut() else { return };
        let level = match judge(&item.action, &seen) {
            Verdict::Refuse(reason) => return self.finish_first(Ending::Refused, reason),
            Verdict::Stale(reason) => return self.finish_first(Ending::Stale, reason),
            Verdict::Level(level) => level,
        };
        let from_partial = item.action.from_partial;
        if let Some(approved) = item.approved.take() {
            return if approved == approval::digest(&item.action, &seen) {
                self.start(&seen, level)
            } else if level == Level::Consequential {
                self.ask(&seen)
            } else {
                self.finish_first(Ending::Stale, "target_changed")
            };
        }
        if level == Level::Consequential {
            return match (from_partial, self.speaking) {
                (true, _) => self.finish_first(Ending::Stale, "unfinished_speech"),
                (false, true) => self.set_stage(Stage::Waiting { until: 0, for_silence: true }),
                (false, false) => self.ask(&seen),
            };
        }
        let clear = level == Level::Navigate && item.action.clause_clear;
        let until = item.arrived.saturating_add(self.settings.edit_wait_ms);
        if (from_partial || self.speaking) && !clear && self.now < until {
            self.set_stage(Stage::Waiting { until, for_silence: false });
        } else {
            self.start(&seen, level);
        }
    }

    fn ask(&mut self, seen: &Observed) {
        if seen.too_much_context {
            return self.finish_first(Ending::Refused, "too_much_to_review");
        }
        let Some(item) = self.queue.front_mut() else { return };
        self.approvals = self.approvals.saturating_add(1);
        let approval = Approval::new(self.approvals, &item.action, seen);
        let may_repeat = self.uncertain.contains(&approval::likeness(&item.action, seen));
        self.out.push(approval.show(&item.action, seen, may_repeat));
        item.stage = Stage::Asking { approval };
    }

    /// The only place that lets an action reach the computer.
    fn start(&mut self, seen: &Observed, level: Level) {
        let Some(item) = self.queue.pop_front() else { return };
        let characters = match &item.action.kind {
            Kind::Type { text, .. } => u64::try_from(text.chars().count()).unwrap_or(u64::MAX),
            _ => 0,
        };
        let limit = PERFORM_LIMIT_MS.saturating_add(characters.saturating_mul(PERFORM_LIMIT_PER_CHAR_MS));
        self.out.push(effect::perform(&item.action));
        self.running = Some(Running {
            until: self.now.saturating_add(limit),
            interrupted: false,
            likeness: (level == Level::Consequential).then(|| approval::likeness(&item.action, seen)),
            action: item.action,
        });
    }

    pub(super) fn finish_running(&mut self, running: Running, ending: Ending, reason: &str) {
        if ending == Ending::Unknown {
            self.remember_uncertain(running.likeness);
        } else if let Some(likeness) = running.likeness {
            self.uncertain.retain(|u| *u != likeness);
        }
        self.settle(&running.action.id, ending, reason);
        self.stop_after_a_miss(ending);
    }

    pub(super) fn remember_uncertain(&mut self, likeness: Option<String>) {
        self.uncertain.extend(likeness);
        while self.uncertain.len() > MAX_UNCERTAIN {
            self.uncertain.pop_front();
        }
    }

    /// Ends the first action without running it.
    pub(super) fn finish_first(&mut self, ending: Ending, reason: &str) {
        let Some(item) = self.queue.pop_front() else { return };
        if let Stage::Asking { approval } = &item.stage {
            self.out.push(effect::approval_hide(&approval.name));
        }
        self.settle(&item.action.id, ending, reason);
        self.stop_after_a_miss(ending);
    }

    /// Later steps were planned on the idea that this one worked.
    fn stop_after_a_miss(&mut self, ending: Ending) {
        if ending != Ending::Done {
            self.cancel_waiting("earlier_step_did_not_finish");
        }
    }

    pub(super) fn cancel_waiting(&mut self, reason: &str) {
        for item in std::mem::take(&mut self.queue) {
            if let Stage::Asking { approval } = &item.stage {
                self.out.push(effect::approval_hide(&approval.name));
            }
            self.settle(&item.action.id, Ending::Cancelled, reason);
        }
    }
}
