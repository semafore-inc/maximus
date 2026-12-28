//! What each event changes.

use serde_json::Value;

use super::asks::{Asks, Source};
use super::report::Known;
use super::{ANEW_LIMIT_MS, MAX_WAITING, Pointer, READY, Stage, Task, TaskState};
use super::{Core, ESCAPE_WINDOW_MS, Ending, Item, MAX_DENIED, MAX_DISPLAYS, MAX_PAST_TASKS, MAX_PICTURED};
use crate::action::{self, Action, Kind};
use crate::effect;
use crate::observed::Observed;
use crate::text::shortened;

const MAX_TITLE: usize = 200;
const MAX_REPLY: usize = 2_000;

const EVENTS: [&str; 23] = [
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
    "seen",
    "names",
    "screen",
    "settings",
    "typed",
    "simple",
    "pointer",
    "clear_memory",
    "ready",
    "tick",
];

fn is_version_1(message: &Value) -> bool {
    message.get("v").and_then(Value::as_u64) == Some(1)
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
        let begins = event.get("state").and_then(Value::as_str) == Some("started");
        if matches!(name, "user_input" | "resume" | "typed" | "simple") || (name == "speech" && begins) {
            // Its own step would have to wait now.
            self.give_here_away();
        }
        match name {
            "stop" => self.stop(),
            "escape" => self.escape(),
            "user_input" => self.user_input(),
            "resume" => self.resume(),
            "approval" => self.answer(event),
            "connection" => self.connection(event),
            "speech" => {
                let is_cut = event.get("cut").is_some_and(|cut| !matches!(cut, Value::Null | Value::Bool(false)));
                self.speech(event.get("state").and_then(Value::as_str).unwrap_or_default(), is_cut);
            }
            "task" => self.task_message(message),
            "action" => self.action_message(message),
            "say" => self.say_message(message),
            "target_checked" => self.target_checked(event),
            "performed" => self.performed(event),
            "frame" => self.frame(event),
            "seen" => self.seen(message),
            "names" => self.controls_named(event),
            "screen" => self.screen(event),
            "settings" => {
                let given = event.get("settings").unwrap_or(&Value::Null);
                self.settings = self.settings.changed_by(given);
                self.wishes.change(given, self.now);
            }
            "typed" => self.typed(event.get("text").and_then(Value::as_str).unwrap_or_default()),
            "simple" => self.simple(event),
            "pointer" => self.pointer = pointer(event, self.now),
            "clear_memory" => {
                self.pointer = None;
                self.names_of_controls.forget_pictures();
                self.control("clear_memory");
            }
            "ready" => self.ready(message),
            "tick" => self.wake_at = None,
            _ => {}
        }
        true
    }

    fn stop(&mut self) {
        self.out.insert(0, effect::release_all());
        self.forget_here();
        if let Some(running) = self.running.take() {
            self.remember_uncertain(running.likeness);
            self.settle_with(&running.action.id, Ending::Unknown, "stopped", &running.known);
        }
        self.cancel_waiting("stopped");
        self.turned_back = None;
        self.all_turned_back.clear();
        self.epoch = self.epoch.saturating_add(1);
        self.asks.settle_all();
        self.task = None;
        self.past_tasks.clear();
        self.reply.clear();
        self.ask_again = false;
        self.last_input = None;
        self.takeover_sent = false;
        self.last_escape = None;
        self.tell_epoch();
        self.control("stop");
    }

    /// A request that closed after a long silence shows that nobody is there. Called whenever one may have closed.
    pub(super) fn note_silence(&mut self) {
        if !self.asks.is_open() && self.is_silent() {
            self.unreachable = true;
            self.live.lapse();
        }
    }

    /// Something new was asked for, so the server may propose steps. The request that was open before stays open.
    pub(super) fn before_asking(&mut self, on_purpose: bool) {
        self.note_silence();
        // Words do not hide that the server went silent. They have no part in the silence if they show no screen.
        let shows_none = self.unreachable && !self.shows_screen();
        if shows_none || (on_purpose && !self.shows_request()) {
            self.silent_ms = 0;
        }
        self.ask_again = false;
        // It was for the request before.
        self.turned_back = None;
        self.queue.iter_mut().for_each(|item| item.insists = None);
        if on_purpose {
            self.all_turned_back.clear();
            self.denied.clear();
        }
        if self.names_used_up() {
            // The app may have put something else in the place of this notice.
            self.shown_bar = None;
        }
    }

    pub(super) fn typed(&mut self, text: &str) {
        if text.trim().is_empty() {
            return;
        }
        self.before_asking(true);
        if !self.asks.is_open() {
            self.typed.clear();
            self.has_unheard = false;
        }
        // Without a connection, the text waits and is sent on the next one.
        self.asks.typed(self.now);
        let newest = self.asks.newest();
        self.typed.extend(crate::text::words(text).into_iter().map(|word| (newest, word)));
        self.send_typed(text);
        self.put_the_question_aside();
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
        let Some(item) = self.queue.front_mut() else { return };
        item.voice_since = None; // no television moves the mouse, so what is said next is likely theirs
        if let Stage::Checking { void, .. } = &mut item.stage {
            *void = true;
        }
    }

    fn resume(&mut self) {
        self.before_asking(true);
        self.asks.resumed(self.now, self.online);
        self.last_input = None;
        self.end_takeover();
        self.send_asked(self.asks.newest(), Source::Resume);
    }

    fn answer(&mut self, event: &Value) {
        let text = |name: &str| event.get(name).and_then(Value::as_str);
        let Some(item) = self.queue.front_mut() else { return };
        let Some(approval) = &item.asked else { return };
        if text("approval") != Some(&approval.name) || text("digest") != Some(&approval.digest) {
            return;
        }
        match event.get("yes") {
            Some(Value::Bool(true)) if matches!(item.stage, Stage::Asking) => {
                item.approved = Some(approval.digest.clone());
                item.stage = READY;
                self.out.push(effect::approval_hide(&approval.name));
                // The person moved the mouse to say yes. That is not a wish to take over.
                self.last_input = None;
                self.end_takeover();
            }
            // A no also counts if the question went away at that moment, to look again.
            Some(Value::Bool(false)) => {
                self.denied.push_back((self.asks.newest(), approval.shown.clone()));
                self.sent.answered(self.asks.newest(), item.texts.clone());
                if self.denied.len() > MAX_DENIED {
                    self.denied.pop_front();
                }
                self.finish_first(Ending::Denied, "person_said_no");
            }
            _ => {}
        }
    }

    fn connection(&mut self, event: &Value) {
        let up = event.get("up") == Some(&Value::Bool(true));
        if self.online {
            // The computer may have slept, so that no tick could say what ran out of time. A new connection must not
            // bring it back.
            self.settle_overdue();
            self.expire_live_view();
        }
        // A second connection without news of a loss means that the first one was lost.
        if self.online && (!up || self.linked) {
            self.lose_connection();
        }
        if up {
            if !self.online {
                // The screen must not come back on for something the person asked long ago.
                self.settle_lost("connection_lost", |asks, now, limit| asks.settle_older(now, limit));
            }
            self.online = true;
            self.linked = true;
            self.names_of_controls.connect();
            self.live.connect(event.get("to").and_then(Value::as_str));
            self.say_hello(event.get("resume").and_then(Value::as_str));
        }
        // Only now, so that how the work ended goes to the new connection, and after the hello.
        self.drop_settled("server_silent");
    }

    /// Settles what was lost with the connection. If nothing is left, the person has to ask again.
    fn settle_lost(&mut self, reason: &str, settle: impl Fn(&mut Asks, u64, u64)) {
        let was_open = self.asks.is_open();
        settle(&mut self.asks, self.now, self.settings.request_idle_ms);
        self.drop_settled(reason);
        self.ask_again |= was_open && !self.asks.is_open();
    }

    /// A server that kept nothing cannot continue the old task.
    fn ready(&mut self, message: &Value) {
        if !self.online {
            return;
        }
        self.live.meet(message);
        self.names_of_controls.meet(message);
        self.takes_here = message.get("local") == Some(&Value::Bool(true));
        self.told_view = None;
        if message.get("resumed") == Some(&Value::Bool(true)) {
            return;
        }
        if let Some(task) = self.task.take() {
            self.leave_behind(task.name);
        }
        self.reply.clear();
        self.drop_work("not_resumed");
        self.settle_lost("not_resumed", |asks, _, _| asks.settle_not_carried());
    }

    fn lose_connection(&mut self) {
        self.online = false;
        self.takes_here = false;
        self.asks.disconnect(self.now);
        self.drop_work("connection_lost");
        // Told on the next connection. If the person is still busy then, a new takeover follows.
        self.end_takeover();
        self.live.disconnect();
        self.look_again();
    }

    /// Whatever the server saw before no longer counts, so it needs a new picture before the next step.
    pub(super) fn look_again(&mut self) {
        self.frames.clear();
        self.pictured.clear();
        self.opened = None;
        self.names_of_controls.forget_pictures();
        self.looked_again = Some(std::collections::BTreeMap::new());
    }

    /// `is_cut` says that nobody heard how the sentence ended, so it may have been a "don't".
    fn speech(&mut self, state: &str, is_cut: bool) {
        match state {
            "started" => {
                self.before_asking(false);
                self.has_unheard = true;
                self.asks.start_speaking(self.now, self.online, !self.unreachable);
                self.send_asked(self.asks.newest(), Source::Speech);
                self.take_back_a_yes();
            }
            // `partial` says nothing new: the speech either started before, or it is over.
            "ended" => {
                if is_cut && self.asks.is_speaking() {
                    self.cut_off = Some(self.asks.newest());
                }
                self.asks.stop_speaking(self.now);
                self.drop_settled("task_finished");
            }
            _ => {}
        }
    }

    /// They were asked about a step, or said yes to it, and then wrote something that may correct it. The question comes back
    /// as a new one when the server has taken up the words. So an answer that was meant for something else says no yes.
    fn put_the_question_aside(&mut self) {
        self.take_back_a_yes();
        let until = self.now.saturating_add(ANEW_LIMIT_MS);
        self.anew = Some(until);
        let Some(item) = self.queue.front_mut() else { return };
        let Some(approval) = &item.asked else { return };
        if matches!(item.stage, Stage::Asking) {
            self.out.push(effect::approval_hide(&approval.name));
        }
        (item.held, item.stage) = (true, Stage::Waiting { until, for_silence: false });
    }

    /// The news that the first step waited for is there, so it goes on.
    fn release_held(&mut self) {
        self.anew = None;
        if let Some(item) = self.queue.front_mut().filter(|item| item.held) {
            item.held = false;
            if matches!(item.stage, Stage::Waiting { .. }) {
                item.stage = READY;
            }
        }
    }

    /// Whoever speaks or types after a yes may be taking it back, so the action asks again.
    fn take_back_a_yes(&mut self) {
        if let Some(item) = self.queue.front_mut() {
            item.approved = None;
        }
    }

    fn frame(&mut self, event: &Value) {
        let number = |name: &str| event.get(name).and_then(Value::as_u64);
        let (Some(frame), Some(display)) = (number("frame"), number("display")) else { return };
        // No picture leaves the computer now, so the server has not seen this one.
        if !self.online || self.live.is_blocked() {
            return;
        }
        if self.frames.len() >= MAX_DISPLAYS && !self.frames.contains_key(&display) {
            return;
        }
        if self.frames.get(&display).is_none_or(|newest| frame > *newest) {
            self.frames.insert(display, frame);
            self.names_of_controls.report(frame, display, self.now);
        }
        if let Some(app) = event.get("app").and_then(Value::as_str).filter(|app| !app.is_empty()) {
            self.pictured.insert((frame, display), shortened(app, MAX_TITLE));
            while self.pictured.len() > MAX_PICTURED {
                self.pictured.pop_first();
            }
        }
        if let Some(first) = &mut self.looked_again {
            first.entry(display).or_insert(frame);
        }
        self.live.report(frame, self.now);
    }

    pub(super) fn is_current(&self, message: &Value) -> bool {
        let epoch = message.get("epoch").and_then(Value::as_u64);
        self.online && is_version_1(message) && epoch == Some(self.epoch)
    }

    /// The person still wants what this message is about, so it counts, and it shows that the server is there.
    fn is_wanted(&mut self, ask: Option<u64>) -> bool {
        let wanted = self.asks.is_unsettled(ask) && !self.is_for_here(ask);
        if wanted {
            self.silent_ms = 0;
            self.unreachable = false;
        }
        wanted
    }

    /// The server took up this request. Whoever said no before they made it may have changed their mind since.
    fn answered(&mut self, ask: u64) {
        self.asks.answer(ask);
        self.denied.retain(|(newest, _)| *newest >= ask);
    }

    fn task_message(&mut self, message: &Value) {
        let number = |name: &str| message.get(name).and_then(Value::as_u64);
        let state = message.get("state").and_then(Value::as_str).unwrap_or_default();
        let (Some(name), Some(rev), Some(ask)) = (action::name(message.get("task")), number("rev"), number("ask"))
        else {
            return;
        };
        let is_known = ["listening", "working", "asking", "done", "failed", "ignored"].contains(&state);
        if !is_known || !self.is_current(message) || self.is_for_here(Some(ask)) {
            // Also what the device does by itself is none of the server's, whatever task it names.
            return;
        }
        if !self.is_wanted(Some(ask)) {
            if matches!(state, "done" | "failed") {
                self.withdraw(&name, rev, ask);
            }
            return;
        }
        if matches!(state, "listening" | "working" | "asking") {
            self.asks.show(ask);
            self.live.come_back();
        }
        // A server that only listens has not answered yet. A noise it ignores says nothing about what was asked before.
        if !matches!(state, "listening" | "ignored") {
            self.answered(ask);
        }
        match state {
            "ignored" => self.asks.settle(ask),
            "done" | "failed" => self.finish_task(&name, rev, ask),
            _ => {
                let title = shortened(message.get("title").and_then(Value::as_str).unwrap_or_default(), MAX_TITLE);
                if state == "listening" {
                    self.heard = Some((ask, title));
                } else {
                    self.report_task(Task { name, rev, ask, state: TaskState::Working, title });
                }
            }
        }
        if state != "listening" && ask == self.asks.newest() {
            self.release_held();
        }
        self.drop_settled("task_finished");
    }

    fn report_task(&mut self, task: Task) {
        // Old news of another task does not replace the one that came after it, while that one is still wanted.
        let is_late = self
            .task
            .as_ref()
            .is_some_and(|t| t.name != task.name && task.ask < t.ask && self.asks.is_unsettled(Some(t.ask)));
        if !is_late && self.accepts_task(&task.name, task.rev) {
            self.task = Some(task);
            self.heard = None;
        }
    }

    /// The server is done with this request and the earlier ones, whatever task it names.
    fn finish_task(&mut self, name: &str, rev: u64, ask: u64) {
        if self.task.as_ref().is_some_and(|t| t.name == name) {
            if !self.accepts_task(name, rev) {
                return;
            }
            self.task.iter_mut().for_each(|t| t.rev = rev);
        }
        self.finish_up_to(ask);
    }

    /// The end of the current task takes permission away even if its own request was settled before. It cannot give any,
    /// so it changes nothing else.
    fn withdraw(&mut self, name: &str, rev: u64, ask: u64) {
        let is_current = self.task.as_ref().is_some_and(|t| t.name == name && rev >= t.rev);
        if is_current && self.asks.was_made(ask) {
            self.finish_up_to(ask);
            self.drop_settled("task_finished");
        }
    }

    fn finish_up_to(&mut self, ask: u64) {
        if let Some(task) = self.task.as_mut().filter(|t| self.asks.is_covered(Some(t.ask), ask)) {
            task.state = TaskState::Finished;
        }
        // Also those of words that are spared now, because the person is still saying them.
        // Not the device's own step, which the server neither began nor knows.
        let here = self.here.as_ref().map(|here| here.ask);
        self.drop_steps(|asks, action| action.ask != here && asks.is_covered(action.ask, ask), "task_finished");
        self.asks.finish(ask);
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
        self.asks.forget_finish();
        self.reply.clear();
        self.drop_work("request_changed");
    }

    fn say_message(&mut self, message: &Value) {
        let text = |name: &str| message.get(name).and_then(Value::as_str);
        let (Some(task), Some(reply)) = (text("task"), text("text")) else { return };
        if !self.is_current(message) {
            return;
        }
        if self.silence_counts() {
            self.silent_ms = 0;
        }
        if self.task.as_ref().is_some_and(|t| t.name == task) {
            self.reply = shortened(reply, MAX_REPLY);
            // The same answer can come twice, and is then shown twice.
            self.shown_bar = None;
        }
    }

    fn action_message(&mut self, message: &Value) {
        if !self.online {
            return;
        }
        let parsed = Action::parse(message);
        if let Ok(action) = &parsed
            && action.epoch == self.epoch
            && self.is_wanted(action.ask)
        {
            self.answered(action.ask.unwrap_or_default());
        }
        if let Some(known) =
            action::name(message.get("id")).and_then(|id| Some((self.names.get(&short_hash(&id))?, id)))
        {
            // Seen before. It never runs again, but the server may have missed how it ended.
            if let (Some((ending, serious)), id) = (*known.0, known.1) {
                self.send_result_with(&id, ending, "already_ended", &Known { serious, ..Known::default() });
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
            self.names.insert(short_hash(id), Some((ending, None)));
        }
        self.send_result(id, ending, reason);
    }

    fn reason_to_drop(&self, action: &Action) -> Option<(Ending, &'static str)> {
        if action.epoch != self.epoch {
            return Some((Ending::Stale, "old_epoch"));
        }
        if !self.asks.is_open() || self.is_for_here(action.ask) {
            return Some((Ending::Stale, "no_request"));
        }
        if !self.asks.is_unsettled(action.ask) {
            return Some((Ending::Stale, "old_request"));
        }
        let Some(task) = self.task.as_ref().filter(|t| t.name == action.task) else {
            return Some((Ending::Stale, "unknown_task"));
        };
        if action.rev < task.rev {
            return Some((Ending::Stale, "old_rev"));
        }
        if action.rev == task.rev && self.asks.is_finished(action.ask) {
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
        self.names.insert(short_hash(&action.id), None);
        // Only a step that belongs to the work shows that the server took up what was said after a silence.
        self.asks.show(action.ask.unwrap_or_default());
        self.live.come_back();
        if matches!(action.kind, Kind::Draw { .. } | Kind::Clear { .. }) {
            self.out.push(effect::overlay(&action));
            self.settle_with(&action.id, Ending::Done, "", &Known { serious: Some(false), ..Known::default() });
            return;
        }
        let pictured = self.pictured.get(&(action.frame, action.display)).cloned();
        if action.ask == Some(self.asks.newest()) {
            self.release_held();
        }
        let insists = self.turned_back.take().filter(|before| before.is_near(action.spot()));
        self.queue.push_back(Item {
            action,
            insists,
            arrived: self.now,
            stage: READY,
            approved: None,
            pictured,
            asked: None,
            texts: Vec::new(),
            held: false,
            voice_since: None,
        });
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
            Stage::Asking => {
                // The app noticed a change while the question was on the screen. Look again when the person's hands are
                // still, and ask again from there.
                let digest = crate::approval::digest(&item.action, &seen);
                if let Some(approval) = item.asked.as_ref().filter(|approval| approval.digest != digest) {
                    item.stage = READY;
                    self.out.push(effect::approval_hide(&approval.name));
                }
            }
        }
    }

    fn performed(&mut self, event: &Value) {
        let id = event.get("id").and_then(Value::as_str);
        let Some(mut running) = self.running.take_if(|r| Some(r.action.id.as_str()) == id) else { return };
        let partly = event.get("partial").is_some_and(|v| v != &Value::Bool(false) && !v.is_null());
        let ending = match event.get("ok") {
            _ if partly => Ending::Unknown,
            Some(Value::Bool(true)) => Ending::Done,
            Some(Value::Bool(false)) if !running.interrupted => Ending::Failed,
            _ => Ending::Unknown,
        };
        if let (Kind::OpenApp { .. }, Some((_, frame))) = (&running.action.kind, &mut self.opened) {
            // It may have come forward only now.
            *frame = self.frames.values().max().copied().unwrap_or(*frame);
        }
        let reason = shortened(event.get("reason").and_then(Value::as_str).unwrap_or_default(), MAX_TITLE);
        let frame = event.get("frame").and_then(Value::as_u64);
        // Allow only counts and flags from the device, never arbitrary screen text.
        if ending == Ending::Done
            && let Some(now) = event.get("now").and_then(Value::as_object)
        {
            let mut facts = serde_json::Map::new();
            for key in ["changed", "focus_moved", "front", "scrolled"] {
                if let Some(value) = now.get(key).and_then(Value::as_bool) {
                    facts.insert(key.to_owned(), Value::Bool(value));
                }
            }
            if let Some(pair) = now.get("text").and_then(Value::as_array)
                && pair.len() == 2
                && pair.iter().all(|v| v.as_u64().is_some())
            {
                facts.insert("text".to_owned(), Value::Array(pair.clone()));
            }
            if let Some(pair) = now.get("state").and_then(Value::as_array)
                && pair.len() == 2
                && pair.iter().all(|v| matches!(v.as_str(), Some("on" | "off" | "mixed")))
            {
                facts.insert("state".to_owned(), Value::Array(pair.clone()));
            }
            if !facts.is_empty() {
                running.known.facts = Some(Value::Object(facts));
            }
        }
        self.finish_running(running, ending, &reason, frame);
    }
}

/// Nothing, if the app did not say where, or said something that is not a place on a display.
fn pointer(event: &Value, at: u64) -> Option<Pointer> {
    let part = |name: &str| {
        let value = event.get(name)?;
        value.as_f64().filter(|v| (0.0..=1000.0).contains(v)).map(|_| value.clone())
    };
    Some(Pointer { at, display: event.get("display")?.as_u64()?, x: part("x")?, y: part("y")? })
}

/// Enough of a hash to tell names apart, at a fixed size however long they are.
pub(super) fn short_hash(name: &str) -> [u8; 16] {
    use sha2::{Digest, Sha256};
    let mut out = [0; 16];
    out.iter_mut().zip(Sha256::digest(name.as_bytes())).for_each(|(o, b)| *o = b);
    out
}
