//! What each event changes.

use serde_json::Value;

use super::{Core, ESCAPE_WINDOW_MS, Ending, Item, LOOK_AFTER_SPEECH_MS, MAX_DISPLAYS, MAX_NAMES, MAX_PAST_TASKS};
use super::{MAX_WAITING, READY, Stage, Task, TaskState};
use crate::action::{self, Action, Kind};
use crate::effect;
use crate::observed::Observed;
use crate::text::shortened;

const MAX_TITLE: usize = 200;
const MAX_REPLY: usize = 2_000;

fn is_version_1(message: &Value) -> bool {
    message.get("v").and_then(Value::as_u64) == Some(1)
}

impl Core {
    /// Returns false for an event the core does not know.
    pub(super) fn apply(&mut self, event: &Value) -> bool {
        let message = event.get("message").unwrap_or(&Value::Null);
        match event.get("event").and_then(Value::as_str).unwrap_or_default() {
            "stop" => self.stop(),
            "escape" => self.escape(),
            "user_input" => self.user_input(),
            "resume" => self.resume(),
            "approval" => self.answer(event),
            "connection" => self.connection(event.get("up") == Some(&Value::Bool(true))),
            "speech" => self.speech(event.get("state").and_then(Value::as_str).unwrap_or_default()),
            "task" => self.task_message(message),
            "action" => self.action_message(message),
            "say" => self.say_message(message),
            "target_checked" => self.target_checked(event),
            "performed" => self.performed(event),
            "frame" => self.frame(event),
            "settings" => {
                self.settings = self.settings.changed_by(event.get("settings").unwrap_or(&Value::Null));
            }
            "tick" => self.wake_at = None,
            _ => return false,
        }
        true
    }

    fn stop(&mut self) {
        self.out.push(effect::release_all());
        if let Some(running) = self.running.take() {
            self.remember_uncertain(running.likeness);
            self.settle(&running.action.id, Ending::Unknown, "stopped");
        }
        self.cancel_waiting("stopped");
        self.epoch = self.epoch.saturating_add(1);
        self.stopped = true;
        self.task = None;
        self.past_tasks.clear();
        self.reply.clear();
        self.last_input = None;
        self.takeover_sent = false;
        self.last_escape = None;
        self.look_until = None;
        self.control("stop");
    }

    fn escape(&mut self) {
        let again = self.last_escape.is_some_and(|last| self.now.saturating_sub(last) <= ESCAPE_WINDOW_MS);
        if again {
            self.stop();
        } else {
            self.last_escape = Some(self.now);
        }
    }

    fn user_input(&mut self) {
        self.last_input = Some(self.now);
        self.interrupt_running();
        if let Some(Item { stage: Stage::Checking { void, .. }, .. }) = self.queue.front_mut() {
            *void = true;
        }
    }

    /// Lets go of whatever is under way. What it did so far is no longer certain.
    fn interrupt_running(&mut self) {
        if let Some(running) = self.running.as_mut().filter(|r| !r.interrupted) {
            running.interrupted = true;
            self.out.push(effect::release_all());
        }
    }

    fn resume(&mut self) {
        self.stopped = false;
        self.last_input = None;
        self.end_takeover();
    }

    fn answer(&mut self, event: &Value) {
        let text = |name: &str| event.get(name).and_then(Value::as_str);
        let Some(item) = self.queue.front_mut() else { return };
        let Stage::Asking { approval } = &item.stage else { return };
        if text("approval") != Some(&approval.name) || text("digest") != Some(&approval.digest) {
            return;
        }
        match event.get("yes") {
            Some(Value::Bool(true)) => {
                let (name, digest) = (approval.name.clone(), approval.digest.clone());
                item.approved = Some(digest);
                item.stage = READY;
                self.out.push(effect::approval_hide(&name));
                // The person moved the mouse to say yes. That is not a wish to take over.
                self.last_input = None;
                self.end_takeover();
            }
            Some(Value::Bool(false)) => self.finish_first(Ending::Denied, "person_said_no"),
            _ => {}
        }
    }

    fn connection(&mut self, up: bool) {
        if up == self.online {
            return;
        }
        self.online = up;
        if up {
            self.send_unsent();
            return;
        }
        self.interrupt_running();
        self.cancel_waiting("connection_lost");
        self.takeover_sent = false;
        self.frames.clear();
        self.looked_again = Some(std::collections::BTreeMap::new());
    }

    fn speech(&mut self, state: &str) {
        match state {
            "started" => {
                // Speaking is a new request, so it also ends the quiet after a Stop.
                self.stopped = false;
                self.speaking = true;
            }
            "partial" => self.speaking = true,
            "ended" => {
                self.speaking = false;
                self.look_until = Some(self.now.saturating_add(LOOK_AFTER_SPEECH_MS));
            }
            _ => {}
        }
    }

    fn frame(&mut self, event: &Value) {
        let number = |name: &str| event.get(name).and_then(Value::as_u64);
        let (Some(frame), Some(display)) = (number("frame"), number("display")) else { return };
        // No picture leaves the computer while the connection is down, so the server has not seen this one.
        if !self.online || (self.frames.len() >= MAX_DISPLAYS && !self.frames.contains_key(&display)) {
            return;
        }
        let newest = self.frames.entry(display).or_insert(frame);
        *newest = (*newest).max(frame);
        if let Some(first) = &mut self.looked_again {
            first.entry(display).or_insert(frame);
        }
    }

    fn is_current(&self, message: &Value) -> bool {
        let epoch = message.get("epoch").and_then(Value::as_u64);
        self.online && !self.stopped && is_version_1(message) && epoch == Some(self.epoch)
    }

    fn task_message(&mut self, message: &Value) {
        if !self.is_current(message) {
            return;
        }
        let state = match message.get("state").and_then(Value::as_str) {
            Some("listening") => TaskState::Listening,
            Some("working" | "asking") => TaskState::Working,
            Some("done" | "failed") => TaskState::Finished,
            _ => return,
        };
        let (Some(name), Some(rev)) = (action::name(message.get("task")), message.get("rev").and_then(Value::as_u64))
        else {
            return;
        };
        let title = shortened(message.get("title").and_then(Value::as_str).unwrap_or_default(), MAX_TITLE);
        if !self.accepts_task(&name, rev, state) {
            return;
        }
        if state == TaskState::Finished {
            self.cancel_waiting("task_finished");
        }
        self.task = Some(Task { name, rev, state, title });
    }

    /// Drops late news about an earlier request, and cancels waiting work when the request changed.
    fn accepts_task(&mut self, name: &str, rev: u64, state: TaskState) -> bool {
        let Some(current) = &self.task else { return true };
        if current.name == name {
            let reopens = current.state == TaskState::Finished && state != TaskState::Finished;
            if rev < current.rev || (rev == current.rev && reopens) {
                return false;
            }
            if rev > current.rev {
                self.request_changed();
            }
            return true;
        }
        if self.past_tasks.iter().any(|past| past == name) {
            return false;
        }
        self.past_tasks.push_back(current.name.clone());
        if self.past_tasks.len() > MAX_PAST_TASKS {
            self.past_tasks.pop_front();
        }
        self.request_changed();
        true
    }

    fn request_changed(&mut self) {
        self.reply.clear();
        self.cancel_waiting("request_changed");
    }

    fn say_message(&mut self, message: &Value) {
        let task = message.get("task").and_then(Value::as_str);
        let same_task = self.task.as_ref().map(|t| t.name.as_str()) == task;
        if let Some(text) =
            message.get("text").and_then(Value::as_str).filter(|_| same_task && self.is_current(message))
        {
            self.reply = shortened(text, MAX_REPLY);
        }
    }

    fn action_message(&mut self, message: &Value) {
        if !self.online {
            return;
        }
        if let Some(known) =
            action::name(message.get("id")).and_then(|id| Some((self.names.get(&short_hash(&id))?, id)))
        {
            // Seen before. It never runs again, but the server may have missed how it ended.
            if let (Some(ending), id) = (*known.0, known.1) {
                self.send_result(&id, ending, "already_ended");
            }
            return;
        }
        let action = match Action::parse(message) {
            Ok(action) => action,
            Err(bad) => {
                if let Some(id) = bad.id {
                    self.send_result(&id, Ending::Refused, bad.reason);
                }
                return;
            }
        };
        match self.reason_to_drop(&action) {
            Some((ending, reason)) => self.send_result(&action.id, ending, reason),
            None => self.accept(action),
        }
    }

    fn reason_to_drop(&self, action: &Action) -> Option<(Ending, &'static str)> {
        if self.stopped || action.epoch != self.epoch {
            return Some((Ending::Stale, "old_epoch"));
        }
        let Some(task) = self.task.as_ref().filter(|t| t.name == action.task) else {
            return Some((Ending::Stale, "unknown_task"));
        };
        if action.rev < task.rev {
            return Some((Ending::Stale, "old_rev"));
        }
        if action.rev == task.rev && task.state == TaskState::Finished {
            return Some((Ending::Stale, "task_finished"));
        }
        if !self.has_seen(action) {
            return Some((Ending::Stale, "look_again"));
        }
        if self.names.len() >= MAX_NAMES {
            return Some((Ending::Refused, "too_many_actions"));
        }
        let waits = !matches!(action.kind, Kind::Draw { .. } | Kind::Clear { .. });
        (waits && self.queue.len() >= MAX_WAITING).then_some((Ending::Refused, "queue_full"))
    }

    /// The picture it was based on is one the server got, and after a lost connection one it got since.
    fn has_seen(&self, action: &Action) -> bool {
        let newest = self.frames.get(&action.display);
        let not_ahead = newest.is_some_and(|newest| action.frame <= *newest);
        match &self.looked_again {
            Some(first) => not_ahead && first.get(&action.display).is_some_and(|first| action.frame >= *first),
            // An app that does not report pictures yet still has every target checked.
            None => self.frames.is_empty() || not_ahead,
        }
    }

    fn accept(&mut self, action: Action) {
        if let Some(task) = self.task.as_mut().filter(|t| action.rev > t.rev) {
            // The news of a correction can arrive after the first action that follows from it.
            task.rev = action.rev;
            task.state = TaskState::Working;
            self.request_changed();
        }
        self.names.insert(short_hash(&action.id), None);
        if matches!(action.kind, Kind::Draw { .. } | Kind::Clear { .. }) {
            self.out.push(effect::overlay(&action));
            self.settle(&action.id, Ending::Done, "");
            return;
        }
        self.queue.push_back(Item { action, arrived: self.now, stage: READY, approved: None });
    }

    fn target_checked(&mut self, event: &Value) {
        let id = event.get("id").and_then(Value::as_str);
        let Some(item) = self.queue.front_mut().filter(|item| Some(item.action.id.as_str()) == id) else { return };
        let seen = Observed::parse(event);
        match &item.stage {
            Stage::Waiting { .. } => {}
            Stage::Checking { void: true, .. } => item.stage = READY,
            Stage::Checking { .. } => self.decide(seen),
            Stage::Asking { approval } => {
                // The app noticed a change while the question was on the screen.
                if approval.digest != crate::approval::digest(&item.action, &seen) {
                    let name = approval.name.clone();
                    item.stage = READY;
                    self.out.push(effect::approval_hide(&name));
                    self.decide(seen);
                }
            }
        }
    }

    fn performed(&mut self, event: &Value) {
        let id = event.get("id").and_then(Value::as_str);
        let Some(running) = self.running.take_if(|r| Some(r.action.id.as_str()) == id) else { return };
        let ending = match event.get("ok") {
            Some(Value::Bool(true)) => Ending::Done,
            Some(Value::Bool(false)) if !running.interrupted => Ending::Failed,
            _ => Ending::Unknown,
        };
        let reason = shortened(event.get("reason").and_then(Value::as_str).unwrap_or_default(), MAX_TITLE);
        self.finish_running(running, ending, &reason);
    }
}

/// Enough of a hash to tell names apart, at a fixed size however long they are.
pub(super) fn short_hash(name: &str) -> [u8; 16] {
    use sha2::{Digest, Sha256};
    let mut out = [0; 16];
    out.iter_mut().zip(Sha256::digest(name.as_bytes())).for_each(|(o, b)| *o = b);
    out
}
