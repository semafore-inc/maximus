//! A second reading of the rules for `ask`, first written from the contract alone, without looking at the core or its
//! tests. Change it only to follow the text of the contract, never to follow the core.
//! It knows which `ask` is settled, whether the request is open, and which accepted steps may still live.
#![allow(dead_code)]

use super::live::Live;
use serde_json::Value;
use std::collections::{HashMap, HashSet};

const KINDS: &str =
    "point highlight circle arrow note clear click double_click right_click drag scroll type key open_app";
const REQUEST_WAIT_MS: u64 = 10_000;
const REQUEST_IDLE_MS: u64 = 60_000;
/// Reasons to turn an action down that this model can judge.
const JUDGED: [&str; 6] = ["old_epoch", "no_request", "old_request", "unknown_task", "old_rev", "task_finished"];

/// One number that the person raised.
#[derive(Default)]
struct Ask {
    settled: bool,
    answered: bool,
    begun: u64,
    /// When the person finished it. None while they are still speaking.
    finished: Option<u64>,
    /// It broke off, so nobody heard its end.
    cut: bool,
    /// The connection that carried it in full, or the last one before it.
    connection: u64,
    /// The newest `ask` whose end spared it.
    spared_by: u64,
    /// Typed, or from `resume`.
    on_purpose: bool,
    /// Spoken words that began while the server was unreachable, and that it has not taken up since.
    dark: bool,
}

#[rustfmt::skip]
struct Task { name: String, rev: u64, ask: u64 }

/// An action that the core accepted.
#[derive(Default)]
struct Step {
    ask: u64,
    epoch: u64,
    /// The rules ended it: new `rev`, other task, lost connection or a held `done`.
    ended: bool,
    /// The core started it. From then on it no longer waits.
    started: bool,
    /// It was carried out, abandoned, or has a result.
    over: bool,
}

/// What `before` thinks of the action in this event.
#[rustfmt::skip]
struct Proposal { id: String, new: bool, task: String, rev: u64, ask: u64, refused: Option<&'static str> }

#[derive(Default)]
pub struct Asks {
    pub epoch: u64,
    /// The number that the person is still saying.
    pub speaking: Option<u64>,
    /// The speech that ended last.
    over: Option<u64>,
    pub offline: bool,
    /// Number 1 is at index 0.
    asks: Vec<Ask>,
    /// Counts the connections that came up.
    pub connection: u64,
    came_up: u64,
    lost: u64,
    /// How long the server was silent while that counted, and the time of the last event.
    silence: u64,
    clock: u64,
    /// A request closed after a silence that was too long, and nothing came for a newer one since.
    unreachable: bool,
    /// The newest `ask` that the last event answered.
    pub answered: u64,
    /// The live view, and what stops every picture.
    pub live: Live,
    task: Option<Task>,
    replaced: HashSet<String>,
    /// The `ask` of a `done` for words that are still being spoken.
    held: Option<u64>,
    seen: HashSet<String>,
    steps: HashMap<String, Step>,
    proposal: Option<Proposal>,
    /// The `id` of the last `check_target`.
    looked: String,
    /// Questions on the screen: `approval` and the `id` it is about.
    shown: Vec<(String, String)>,
    under_way: Option<String>,
}

#[rustfmt::skip]
fn text<'a>(value: &'a Value, name: &str) -> &'a str { value[name].as_str().unwrap_or_default() }

/// The short ones.
#[rustfmt::skip]
impl Asks {
    pub fn new() -> Self { Self { epoch: 1, ..Self::default() } }
    pub fn newest(&self) -> u64 { self.asks.len() as u64 }
    pub fn is_open(&self) -> bool { self.speaking.is_some() || self.asks.iter().any(|a| !a.settled) }
    /// The screen is sent for a request.
    pub fn wants_screen(&self) -> bool { self.shows_screen() && !self.offline && !self.live.is_blocked() }
    /// Silence counts while the screen is sent, and while a reachable server leaves dark words open.
    fn counts(&self) -> bool { self.is_open() && !self.offline && (self.shows_screen() || !self.unreachable) }
    fn shows_screen(&self) -> bool {
        self.asks.iter().zip(1..).any(|(a, n)| !a.dark && (!a.settled || self.speaking == Some(n)))
    }
    pub fn may_run(&self, id: &str) -> bool { self.steps.get(id).is_some_and(|step| self.lives(step)) }
    fn lives(&self, s: &Step) -> bool { !s.ended && !s.over && s.epoch == self.epoch && self.unsettled(s.ask) }
    fn get(&self, ask: u64) -> Option<&Ask> { self.asks.get(usize::try_from(ask.checked_sub(1)?).ok()?) }
    fn unsettled(&self, ask: u64) -> bool { self.get(ask).is_some_and(|a| !a.settled) }
    pub fn is_being_said(&self, id: &str) -> bool { self.steps.get(id).is_some_and(|step| self.speaking.is_some_and(|n| n <= step.ask)) }
    /// Nobody will hear the end of what this step came from: the last words that were over, if they broke off.
    pub fn has_no_end(&self, id: &str) -> bool {
        let Some(step) = self.steps.get(id) else { return false };
        let words = self.asks.iter().zip(1..).filter(|(ask, number)| {
            *number <= step.ask && !ask.settled && !ask.on_purpose && ask.finished.is_some()
        });
        words.last().is_some_and(|(ask, _)| ask.cut)
    }
    fn break_off(&mut self, is_cut: bool) {
        let index = self.over.filter(|_| is_cut).and_then(|number| usize::try_from(number.checked_sub(1)?).ok());
        index.and_then(|index| self.asks.get_mut(index)).into_iter().for_each(|ask| ask.cut = true);
    }
    /// The `rev` of the current task, if this is its name.
    pub fn current_rev(&self, name: &str) -> Option<u64> { self.task.as_ref().filter(|t| t.name == name).map(|t| t.rev) }
    /// News of the end of `last` left this `ask` alone before, so it does so again.
    pub fn is_spared(&self, ask: u64, last: u64) -> bool { ask < last && self.get(ask).is_some_and(|a| a.spared_by >= last) }
    fn end_steps(&mut self, last: u64) { self.steps.values_mut().filter(|s| s.ask <= last).for_each(|s| s.ended = true) }
    fn settle(&mut self, which: impl Fn(u64, &Ask) -> bool) {
        self.asks.iter_mut().zip(1..).for_each(|(a, number)| a.settled = a.settled || which(number, a));
    }
    fn on_lost(&mut self, now: u64) {
        if !self.offline { (self.offline, self.lost) = (true, now); self.end_steps(u64::MAX); self.live.on_lost(); }
    }
    /// The step that was under way is no longer: carried out or abandoned.
    fn leave_step(&mut self) {
        self.under_way.take().and_then(|id| self.steps.get_mut(&id)).into_iter().for_each(|step| step.over = true);
    }
}

impl Asks {
    pub fn before(&mut self, event: &Value, now: u64) {
        self.proposal = None;
        self.answered = 0;
        if self.counts() {
            self.silence += now.saturating_sub(self.clock);
        }
        self.live.pass(now.saturating_sub(self.clock));
        self.clock = now;
        self.run_out(now);
        self.live_view_runs_out();
        let message = &event["message"];
        // With another epoch or without a connection a message changes nothing. A `ready` may lack its epoch.
        let current = !self.offline && message["epoch"] == self.epoch;
        match text(event, "event") {
            "settings" => self.live.on_settings(&event["settings"]),
            "frame" if !self.offline => self.live.on_picture(event, now),
            "seen" if current => self.live.on_seen(message, now),
            "screen" if self.live.on_screen(event) => {
                self.settle_and_hush(|_, _| true);
                self.end_steps(u64::MAX);
            }
            "task" if current => self.on_task(message),
            "action" => self.on_action(message, current),
            "say" if current && self.counts() => self.silence = 0,
            "typed" => self.raise(now, true, true),
            "resume" => self.raise(now, false, true),
            "speech" if event["state"] == "started" => {
                // New speech ends the words before it. The request stays open in between.
                self.raise(now, false, false);
                self.stop_speaking(Some(now));
                self.speaking = Some(self.newest());
            }
            "speech" if event["state"] == "ended" => {
                let is_news = self.speaking.is_some();
                self.stop_speaking(Some(now));
                self.break_off(is_news && event["cut"] == true);
            }
            "speech" if event["state"] == "complete" => self.break_off(event["cut"] == true),
            "stop" => {
                self.settle_and_hush(|_, _| true);
                self.task = None;
                self.replaced.clear();
            }
            "connection" if event["up"] == true => self.on_up(now),
            "connection" => self.on_lost(now),
            "ready" if !self.offline && message["resumed"] == true => self.live.on_ready(message),
            "ready" if message["resumed"] == false && (current || !self.offline && message["epoch"].is_null()) => {
                self.live.on_ready(message);
                let connection = self.connection;
                self.settle_and_hush(|_, a| a.connection < connection);
                self.drop_task();
            }
            "performed" if self.under_way.as_deref() == event["id"].as_str() => self.leave_step(),
            _ => {}
        }
        self.notice_silence();
    }

    /// The server counts as unreachable once a request has closed after such a silence, and the live view stops with it.
    fn notice_silence(&mut self) {
        if !self.is_open() && self.silence >= REQUEST_IDLE_MS {
            (self.unreachable, self.live.stopped) = (true, true);
        }
    }

    /// The server confirmed no picture for too long.
    fn live_view_runs_out(&mut self) {
        if self.live.runs_out() && !self.is_open() {
            self.unreachable = true;
        }
    }

    /// Settles what ran out of time. Without a connection no time runs; `on_up` judges that time.
    fn run_out(&mut self, now: u64) {
        if self.offline || !self.is_open() {
            return;
        }
        let (silence, came_up) = (self.silence, self.came_up);
        if silence >= REQUEST_IDLE_MS + REQUEST_WAIT_MS {
            return self.settle_and_hush(|_, _| true);
        }
        let waited = |since: u64| now.saturating_sub(since.max(came_up)) >= REQUEST_WAIT_MS;
        self.settle(|_, a| a.finished.is_some_and(waited) && (!a.answered || silence >= REQUEST_IDLE_MS));
    }

    fn raise(&mut self, now: u64, typed: bool, finished: bool) {
        // Only speech is still being said when it is raised.
        let on_purpose = finished;
        self.notice_silence();
        if self.unreachable && !self.shows_screen() || on_purpose && !self.wants_screen() {
            self.silence = 0;
        }
        self.asks.push(Ask {
            begun: now,
            finished: finished.then_some(now),
            on_purpose,
            dark: !on_purpose && self.unreachable,
            // The next connection carries text in full. For anything else it only hears that it was asked.
            connection: self.connection + u64::from(self.offline && typed),
            ..Ask::default()
        });
    }

    /// Settles as Stop, silence and a connection do: such words no longer count as speech.
    fn settle_and_hush(&mut self, which: impl Fn(u64, &Ask) -> bool) {
        let hush = self.speaking.is_some_and(|n| self.get(n).is_some_and(|a| a.settled || which(n, a)));
        self.settle(which);
        if hush {
            self.stop_speaking(None);
        }
    }

    /// The words are over, so a `done` that waited for that counts now.
    fn stop_speaking(&mut self, finished: Option<u64>) {
        self.over = self.speaking.or(self.over);
        let index = self.speaking.take().map_or(usize::MAX, |n| n as usize - 1);
        self.asks.get_mut(index).into_iter().for_each(|a| a.finished = finished);
        if let Some(last) = self.held.take() {
            self.settle(|n, _| n <= last);
        }
    }

    fn on_up(&mut self, now: u64) {
        // The very first connection loses nothing. A later one without news before it means the old one was lost.
        if self.connection > 0 {
            self.on_lost(now);
        }
        if self.offline {
            let lost = self.lost;
            self.settle_and_hush(|_, a| now.saturating_sub(a.begun.max(lost)) > REQUEST_IDLE_MS);
        }
        if self.connection == 0 && !self.offline {
            // Nothing was lost before the first connection, so it carries what was asked before.
            self.asks.iter_mut().for_each(|a| a.connection = 1);
        }
        self.connection += 1;
        self.live.on_up();
        (self.offline, self.came_up) = (false, now);
    }

    /// A message for an unsettled `ask` is a sign of life. Says whether it is one. If it `shows`, the screen may be sent
    /// for that `ask` and the ones before.
    fn hear(&mut self, ask: u64, answers: bool, shows: bool) -> bool {
        let counts = self.unsettled(ask);
        if counts {
            (self.silence, self.unreachable) = (0, false);
            if shows {
                self.live.come_back();
            }
            self.answered = if answers { ask } else { 0 };
            for (a, _) in self.asks.iter_mut().zip(1..).filter(|(_, n)| *n <= ask) {
                a.dark &= !shows;
                a.answered |= answers;
            }
        }
        counts
    }

    /// A higher `rev` of the current task ends every step and a `done` that still waits.
    fn raise_rev(&mut self, name: &str, rev: u64) {
        if let Some(task) = self.task.as_mut().filter(|t| t.name == name && rev > t.rev) {
            task.rev = rev;
            self.held = None;
            self.end_steps(u64::MAX);
        }
    }

    fn on_task(&mut self, message: &Value) {
        let (name, state) = (text(message, "task"), text(message, "state"));
        let ask = message["ask"].as_u64().unwrap_or(0);
        let known = ["listening", "working", "asking", "done", "failed", "ignored"].contains(&state);
        let Some(rev) = message["rev"].as_u64().filter(|_| known) else { return };
        let shows = ["listening", "working", "asking"].contains(&state);
        let counts = self.hear(ask, !["listening", "ignored"].contains(&state), shows);
        let current = self.current_rev(name);
        // The current task may still take away what is older than an `ask` that is already settled.
        let late = current.is_some() && self.get(ask).is_some_and(|a| a.settled);
        match state {
            "ignored" if counts => self.settle(|n, _| n == ask),
            _ if current.is_some_and(|newest| rev < newest) => {}
            "working" | "asking" if counts => self.on_work(name, rev, ask),
            "done" | "failed" if counts || late => {
                let higher = if counts { rev } else { 0 };
                self.raise_rev(name, higher);
                let spared: Vec<u64> = (1..ask).filter(|n| self.is_spared(*n, ask)).collect();
                self.steps
                    .values_mut()
                    .filter(|s| s.ask <= ask && !spared.contains(&s.ask))
                    .for_each(|s| s.ended = true);
                if self.speaking == Some(ask) {
                    self.held = Some(ask);
                } else {
                    // Earlier words that are still being spoken are spared, and need an answer of their own.
                    for (a, _) in self.asks.iter_mut().zip(1..).filter(|(a, n)| *n < ask && a.spared_by < ask) {
                        if !a.settled && a.finished.is_none() {
                            (a.answered, a.spared_by) = (false, ask);
                        }
                    }
                    self.settle(|n, a| n <= ask && !(n < ask && a.spared_by >= ask));
                }
            }
            _ => {}
        }
    }

    /// The current task is gone, and its name with it.
    fn drop_task(&mut self) {
        self.replaced.extend(self.task.take().map(|t| t.name));
        self.end_steps(u64::MAX);
    }

    fn on_work(&mut self, name: &str, rev: u64, ask: u64) {
        if self.current_rev(name).is_some() {
            self.raise_rev(name, rev);
        } else {
            let older = self.task.as_ref().is_some_and(|t| ask < t.ask && self.unsettled(t.ask));
            if older || self.replaced.contains(name) {
                return;
            }
            self.drop_task();
            self.held = None;
        }
        self.task = Some(Task { name: name.into(), rev, ask });
    }

    fn on_action(&mut self, message: &Value, current: bool) {
        let (id, name) = (text(message, "id").to_owned(), text(message, "task").to_owned());
        let (ask, rev) = (message["ask"].as_u64().unwrap_or(0), message["rev"].as_u64());
        let readable = rev.is_some() && KINDS.split(' ').any(|kind| message["kind"] == kind);
        // An `id` is used up by any action that names it, also by one that is turned down. Offline, nothing is.
        let new = self.offline || self.seen.insert(id.clone());
        let refused = match self.current_rev(&name) {
            _ if !readable => Some("it cannot be read"),
            _ if !current => Some("it has another epoch or came without a connection"),
            _ if !self.hear(ask, true, false) => Some("its ask is settled or was never sent"),
            _ if self.live.is_blocked() => Some("nobody can see the screen"),
            None => Some("it does not name the current task"),
            newest if rev < newest => Some("its rev is old"),
            // A higher `rev` would mean that the work goes on after all.
            newest if rev == newest && self.held.is_some_and(|last| ask <= last) => {
                Some("its request was finished while the person still said it")
            }
            _ => None,
        };
        self.proposal = Some(Proposal { id, new, task: name, rev: rev.unwrap_or(0), ask, refused });
    }

    pub fn after(&mut self, _event: &Value, effects: &[Value]) -> Result<(), String> {
        for effect in effects.iter().filter(|e| e["effect"] == "epoch") {
            self.epoch = effect["epoch"].as_u64().unwrap_or(self.epoch);
        }
        if let Some(proposal) = self.proposal.take().filter(|p| p.new) {
            self.judge(proposal, effects)?;
        }
        for number in effects.iter().map(|e| &e["payload"]).filter(|p| p["event"] == "asked") {
            let resumed = number["ask"].as_u64().and_then(|n| self.get(n)).is_some_and(|a| a.on_purpose);
            if number["from"] != if resumed { "resume" } else { "speech" } {
                return Err(format!("{number} came from somewhere else"));
            }
        }
        effects.iter().for_each(|effect| self.follow(effect));
        self.check_the_ended()
    }

    /// Compares what the core did with a new action with what the contract allows.
    fn judge(&mut self, proposal: Proposal, effects: &[Value]) -> Result<(), String> {
        let Proposal { id, task, rev, ask, refused, .. } = proposal;
        let mut results = effects.iter().filter(|e| e["track"] == "maximus.result").map(|e| &e["payload"]);
        let result = results.find(|r| r["id"] == *id);
        // Without a connection no result can be sent. Then only work on it shows that it was accepted.
        let works = effects.iter().any(|e| e["id"] == *id || e["effect"] == "draw");
        let accepted = if self.offline { works } else { result.is_none_or(|r| r["status"] == "done") };
        let reason = result.map_or("", |r| text(r, "reason"));
        match refused {
            Some(why) if accepted => return Err(format!("{id} was accepted, but {why}")),
            None if accepted => {
                // Only now is it known that its `rev` counts. A higher one ends the steps before it.
                self.raise_rev(&task, rev);
                // It shows the screen for its `ask` and the ones before.
                self.asks.iter_mut().zip(1..).filter(|(_, n)| *n <= ask).for_each(|(a, _)| a.dark = false);
                self.live.come_back();
                self.steps.insert(id, Step { ask, epoch: self.epoch, ..Step::default() });
            }
            None if JUDGED.contains(&reason) => return Err(format!("{id} is allowed, but was turned down: {reason}")),
            _ => {}
        }
        Ok(())
    }

    /// Remembers what is asked about, under way and finished.
    fn follow(&mut self, effect: &Value) {
        let id = text(effect, "id");
        match text(effect, "effect") {
            "check_target" => self.looked = id.into(),
            "approval_show" => {
                self.shown.retain(|(_, about)| *about != self.looked);
                self.shown.push((text(effect, "approval").into(), self.looked.clone()));
            }
            "approval_hide" => self.shown.retain(|(name, _)| name != text(effect, "approval")),
            "perform" => {
                self.under_way = Some(id.into());
                self.steps.get_mut(id).into_iter().for_each(|step| step.started = true);
            }
            "release_all" => self.leave_step(),
            "send" if effect["track"] == "maximus.result" => {
                let id = text(&effect["payload"], "id");
                self.under_way = self.under_way.take().filter(|current| current != id);
                self.steps.get_mut(id).into_iter().for_each(|step| step.over = true);
            }
            _ => {}
        }
    }

    /// Nothing that ended may still be asked about, under way or waiting.
    fn check_the_ended(&self) -> Result<(), String> {
        let waits = |s: &Step| !self.offline && !s.started && !s.over && !self.lives(s);
        let asked = self.shown.iter().map(|(_, id)| id).find(|id| !self.may_run(id)).map(|id| (id, "asked about"));
        let runs = self.under_way.as_ref().filter(|id| !self.may_run(id)).map(|id| (id, "under way"));
        let waiting = self.steps.iter().find(|(_, step)| waits(step)).map(|(id, _)| (id, "waiting"));
        asked.or(runs).or(waiting).map_or(Ok(()), |(id, what)| Err(format!("{id} is over, but still {what}")))
    }
}
