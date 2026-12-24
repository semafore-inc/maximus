//! What each event changes.

use serde_json::Value;

use super::{Core, ESCAPE_WINDOW_MS, Ending, Item, MAX_DISPLAYS, MAX_PAST_TASKS};
use super::{MAX_WAITING, READY, Stage, Task, TaskState};
use crate::action::{self, Action, Kind};
use crate::effect;
use crate::observed::Observed;
use crate::text::shortened;

const MAX_TITLE: usize = 200;
const MAX_REPLY: usize = 2_000;

const EVENTS: [&str; 18] = [
    "stop",
    "escape",
    "user_input",
    "resume",
    "approval",
    "connection",
    "speech",
    "task",
    "action",
    "say",
    "target_checked",
    "performed",
    "frame",
    "settings",
    "typed",
    "clear_memory",
    "ready",
    "tick",
];

fn is_version_1(message: &Value) -> bool {
    message.get("v").and_then(Value::as_u64) == Some(1)
}

fn names_a_task(message: &Value) -> bool {
    action::name(message.get("task")).is_some() && message.get("rev").is_some_and(Value::is_u64)
}

impl Core {
    /// Returns false for an event the core does not know.
    pub(super) fn apply(&mut self, event: &Value) -> bool {
        let message = event.get("message").unwrap_or(&Value::Null);
        let name = event.get("event").and_then(Value::as_str).unwrap_or_default();
        if !EVENTS.contains(&name) {
            return false;
        }
        if name != "connection" {
            // What ran out of time before this event is over, even if the tick for it is late.
            self.expire();
        }
        match name {
            "stop" => self.stop(),
            "escape" => self.escape(),
            "user_input" => self.user_input(),
            "resume" => self.resume(),
            "approval" => self.answer(event),
            "connection" => self.connection(event),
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
            "typed" => self.typed(event.get("text").and_then(Value::as_str).unwrap_or_default()),
            "clear_memory" => self.control("clear_memory"),
            "ready" => self.ready(message),
            "tick" => self.wake_at = None,
            _ => {}
        }
        true
    }

    fn stop(&mut self) {
        self.out.insert(0, effect::release_all());
        if let Some(running) = self.running.take() {
            self.remember_uncertain(running.likeness);
            self.settle(&running.action.id, Ending::Unknown, "stopped");
        }
        self.cancel_waiting("stopped");
        self.epoch = self.epoch.saturating_add(1);
        self.asked = false;
        self.task = None;
        self.past_tasks.clear();
        self.reply.clear();
        self.ask_again = false;
        // The app may stop listening as well, and never say that the speech ended.
        self.speaking = false;
        self.last_input = None;
        self.takeover_sent = false;
        self.last_escape = None;
        self.answer_due = None;
        self.tell_epoch();
        self.control("stop");
    }

    /// The person asked for something, so the server may propose steps.
    fn open_request(&mut self) {
        self.ask = self.ask.saturating_add(1);
        if self.asked {
            // The server gets its usual time to answer, but noise must not hide that it went silent.
            let latest = self.settings.request_idle_ms.saturating_sub(self.settings.request_wait_ms);
            self.silent_ms = self.silent_ms.min(latest);
        } else {
            self.start_from_this_ask();
            self.silent_ms = 0;
        }
        self.wanted.insert(self.ask);
        self.asked = true;
        self.ask_again = false;
        self.fresh_ask = self.online.then_some(self.ask);
        self.offline_since = self.now;
        self.wait_for_answer();
    }

    /// Nothing from before the newest `ask` belongs to the open request.
    fn start_from_this_ask(&mut self) {
        self.opened_ask = self.ask;
        self.wanted = std::iter::once(self.ask).collect();
    }

    /// The screen is not left on for a server that says nothing.
    pub(super) fn wait_for_answer(&mut self) {
        self.answer_due = Some(self.now.saturating_add(self.settings.request_wait_ms));
    }

    pub(super) fn close_request(&mut self, reason: &str) {
        self.asked = false;
        self.answer_due = None;
        if let Some(task) = &mut self.task {
            task.state = TaskState::Finished;
        }
        self.drop_work(reason);
    }

    /// The message is about the open request, not about one that closed or one the person never made.
    fn is_about_the_request(&self, ask: Option<u64>) -> bool {
        self.asked && ask.is_some_and(|ask| (self.opened_ask..=self.ask).contains(&ask))
    }

    /// Nothing newer than this waits for the server, apart from what it ignored.
    fn is_newest_wanted(&self, ask: u64) -> bool {
        self.wanted.last().is_none_or(|newest| ask >= *newest)
    }

    /// The server finished what the person last asked for, and the person is not saying more.
    fn close_if_finished(&mut self) {
        let finished = self.finished_ask.is_some_and(|ask| self.is_newest_wanted(ask));
        if self.asked && !self.speaking && finished {
            self.close_request("task_finished");
        }
    }

    fn typed(&mut self, text: &str) {
        if text.trim().is_empty() {
            return;
        }
        self.open_request();
        // Without a connection, the text waits and is sent on the next one.
        self.fresh_ask = Some(self.ask);
        self.send_typed(text);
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

    fn resume(&mut self) {
        self.open_request();
        self.last_input = None;
        self.end_takeover();
        self.send_asked();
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

    fn connection(&mut self, event: &Value) {
        let up = event.get("up") == Some(&Value::Bool(true));
        // The computer may have slept, so that no tick could say how long the server was silent.
        let silent = self.is_silent_too_long();
        // A second connection without news of a loss means that the first one was lost.
        if self.online && (!up || self.linked) {
            self.lose_connection();
        }
        if up {
            self.close_if_offline_too_long();
            self.online = true;
            self.linked = true;
            self.say_hello(event.get("resume").and_then(Value::as_str));
        }
        if silent {
            // Only now, so that how the work ended goes to the new connection, and after the hello.
            self.close_request("server_silent");
        }
    }

    /// The screen must not come back on for something the person asked long ago.
    fn close_if_offline_too_long(&mut self) {
        let gone = self.now.saturating_sub(self.offline_since);
        if self.online || !self.asked || gone <= self.settings.request_idle_ms {
            return;
        }
        self.close_request("connection_lost");
        self.ask_again = true;
        self.forget_unsent_requests();
    }

    /// A server that kept nothing cannot continue the old task.
    fn ready(&mut self, message: &Value) {
        if message.get("resumed") == Some(&Value::Bool(true)) {
            return;
        }
        if let Some(task) = self.task.take() {
            self.leave_behind(task.name);
        }
        self.reply.clear();
        if self.asked && self.fresh_ask != Some(self.ask) {
            self.close_request("not_resumed");
            self.ask_again = true;
        } else {
            self.start_from_this_ask();
            self.drop_work("not_resumed");
        }
    }

    fn lose_connection(&mut self) {
        self.online = false;
        self.offline_since = self.now;
        self.fresh_ask = None;
        self.drop_work("connection_lost");
        // Told on the next connection. If the person is still busy then, a new takeover follows.
        self.end_takeover();
        self.frames.clear();
        self.looked_again = Some(std::collections::BTreeMap::new());
    }

    fn speech(&mut self, state: &str) {
        match state {
            "started" => {
                self.open_request();
                self.send_asked();
                self.start_speaking();
            }
            // `partial` says nothing new: the speech either started before, or it is over.
            "ended" => {
                self.speaking = false;
                if self.answer_due.is_some() {
                    self.wait_for_answer();
                }
                self.close_if_finished();
            }
            _ => {}
        }
    }

    /// Whoever speaks after a yes may be taking it back, so the action asks again once they are silent.
    fn start_speaking(&mut self) {
        self.speaking = true;
        if let Some(item) = self.queue.front_mut() {
            item.approved = None;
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
        self.online && is_version_1(message) && epoch == Some(self.epoch)
    }

    fn task_message(&mut self, message: &Value) {
        let ask = message.get("ask").and_then(Value::as_u64);
        if !self.is_about_the_request(ask) || !self.is_current(message) {
            return;
        }
        let ask = ask.unwrap_or_default();
        let state = match message.get("state").and_then(Value::as_str) {
            Some("listening") => TaskState::Listening,
            Some("working" | "asking") => TaskState::Working,
            Some("done" | "failed") => TaskState::Finished,
            Some("ignored") => {
                if names_a_task(message) {
                    self.ignore(ask);
                }
                return;
            }
            _ => return,
        };
        let (Some(name), Some(rev)) = (action::name(message.get("task")), message.get("rev").and_then(Value::as_u64))
        else {
            return;
        };
        self.silent_ms = 0;
        // News from before the server heard the rest of the request cannot end or replace what came of it.
        if self.task.as_ref().is_some_and(|t| ask < t.ask) {
            return;
        }
        let newest = self.is_newest_wanted(ask);
        if state == TaskState::Finished && !newest {
            if self.task.as_ref().is_some_and(|t| t.name == name && t.rev == rev) {
                self.finished_ask = Some(ask);
            }
            return;
        }
        if !self.accepts_task(&name, rev) {
            return;
        }
        let title = shortened(message.get("title").and_then(Value::as_str).unwrap_or_default(), MAX_TITLE);
        let goes_on = self.task.as_ref().filter(|t| t.name == name && t.state != TaskState::Finished);
        let began = goes_on.map_or(ask, |t| t.began);
        self.task = Some(Task { name, rev, ask, began, state, title });
        self.finished_ask = None;
        // A server that only listens has not answered yet.
        if newest && state != TaskState::Listening {
            self.answer_due = None;
        }
        if state == TaskState::Finished {
            self.finish_task(ask);
        }
    }

    fn finish_task(&mut self, ask: u64) {
        if let Some(task) = &mut self.task {
            task.state = TaskState::Finished;
        }
        self.drop_work("task_finished");
        self.finished_ask = Some(ask);
        self.close_if_finished();
    }

    /// What the person said last was not meant for Maximus. That says nothing about work they asked for before.
    fn ignore(&mut self, ask: u64) {
        self.silent_ms = 0;
        self.wanted.remove(&ask);
        if ask != self.ask {
            return;
        }
        self.answer_due = None;
        if self.has_unfinished_task() && self.task.as_ref().is_some_and(|t| t.began < ask) {
            // Its own end may have come during the noise.
            self.close_if_finished();
        } else {
            self.finish_task(ask);
        }
    }

    /// Drops late news about an earlier request, and cancels waiting work when the request changed.
    fn accepts_task(&mut self, name: &str, rev: u64) -> bool {
        let current = self.task.as_ref().filter(|t| t.name == name);
        if let Some(current) = current {
            if rev < current.rev {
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
        if let Some(old) = self.task.take() {
            self.leave_behind(old.name);
        }
        self.request_changed();
        true
    }

    fn leave_behind(&mut self, task: String) {
        self.past_tasks.push_back(task);
        if self.past_tasks.len() > MAX_PAST_TASKS {
            self.past_tasks.pop_front();
        }
    }

    fn request_changed(&mut self) {
        self.finished_ask = None;
        self.reply.clear();
        self.drop_work("request_changed");
    }

    fn say_message(&mut self, message: &Value) {
        let text = |name: &str| message.get(name).and_then(Value::as_str);
        let (Some(task), Some(reply)) = (text("task"), text("text")) else { return };
        if !self.is_current(message) {
            return;
        }
        self.silent_ms = 0;
        if self.task.as_ref().is_some_and(|t| t.name == task) {
            self.reply = shortened(reply, MAX_REPLY);
        }
    }

    fn action_message(&mut self, message: &Value) {
        if !self.online {
            return;
        }
        let parsed = Action::parse(message);
        if parsed.as_ref().is_ok_and(|a| a.epoch == self.epoch && self.is_about_the_request(a.ask)) {
            self.silent_ms = 0;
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
        let action = match parsed {
            Ok(action) => action,
            Err(bad) => {
                if let Some(id) = bad.id {
                    self.turn_down(&id, Ending::Refused, bad.reason);
                }
                return;
            }
        };
        match self.reason_to_drop(&action) {
            Some((ending, reason)) => self.turn_down(&action.id, ending, reason),
            None => self.accept(action),
        }
    }

    /// Answers an action that is not accepted. Its name is used up, so a copy cannot run later.
    fn turn_down(&mut self, id: &str, ending: Ending, reason: &str) {
        if !self.names_used_up() {
            self.names.insert(short_hash(id), Some(ending));
        }
        self.send_result(id, ending, reason);
    }

    fn reason_to_drop(&self, action: &Action) -> Option<(Ending, &'static str)> {
        if action.epoch != self.epoch {
            return Some((Ending::Stale, "old_epoch"));
        }
        if !self.asked {
            return Some((Ending::Stale, "no_request"));
        }
        if !self.is_about_the_request(action.ask) {
            return Some((Ending::Stale, "old_request"));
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

    pub(super) fn names_used_up(&self) -> bool {
        self.names.len() >= self.name_limit
    }

    fn accept(&mut self, action: Action) {
        if self.names_used_up() {
            // Forgetting a name would make it usable again. A new core starts with an empty memory.
            self.send_result(&action.id, Ending::Refused, "too_many_actions");
            return;
        }
        if let Some(task) = self.task.as_mut().filter(|t| action.rev > t.rev) {
            // The news of a correction can arrive after the first action that follows from it.
            task.rev = action.rev;
            task.state = TaskState::Working;
            self.request_changed();
        }
        if self.finished_ask.is_some_and(|finished| action.ask > Some(finished)) {
            // The task carries on for the newer request.
            self.finished_ask = None;
        }
        self.names.insert(short_hash(&action.id), None);
        if matches!(action.kind, Kind::Draw { .. } | Kind::Clear { .. }) {
            self.out.push(effect::overlay(&action));
            self.settle(&action.id, Ending::Done, "");
            return;
        }
        self.queue.push_back(Item { action, arrived: self.now, stage: READY, approved: None, asked_about: false });
    }

    fn target_checked(&mut self, event: &Value) {
        let id = event.get("id").and_then(Value::as_str);
        let Some(item) = self.queue.front_mut().filter(|item| Some(item.action.id.as_str()) == id) else { return };
        // Without the number of the latest look, this could be an old answer. The look then ends by itself.
        if event.get("check").and_then(Value::as_u64) != Some(self.checks) {
            return;
        }
        let seen = Observed::parse(event);
        match &item.stage {
            Stage::Waiting { .. } => {}
            Stage::Checking { void: true, .. } => item.stage = READY,
            Stage::Checking { .. } => self.decide(seen),
            Stage::Asking { approval } => {
                // The app noticed a change while the question was on the screen. Look again when the person's hands are
                // still, and ask again from there.
                if approval.digest != crate::approval::digest(&item.action, &seen) {
                    let name = approval.name.clone();
                    item.stage = READY;
                    self.out.push(effect::approval_hide(&name));
                }
            }
        }
    }

    fn performed(&mut self, event: &Value) {
        let id = event.get("id").and_then(Value::as_str);
        let Some(running) = self.running.take_if(|r| Some(r.action.id.as_str()) == id) else { return };
        let partly = event.get("partial").is_some_and(|v| v != &Value::Bool(false) && !v.is_null());
        let ending = match event.get("ok") {
            _ if partly => Ending::Unknown,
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
