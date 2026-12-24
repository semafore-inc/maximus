//! A second reading of "When a request is open" in the contract, to compare the core with. It shares no code with the
//! core, and it keeps every request the person ever made, so that nothing depends on what was thrown away.
#![allow(dead_code)]

use std::collections::{HashMap, HashSet};

use serde_json::Value;

const WAIT: u64 = 10_000;
const IDLE: u64 = 60_000;

struct Ask {
    settled: bool,
    answered: bool,
    /// When the person had said all of it.
    said: Option<u64>,
    /// When it was made, or when the connection was lost after that.
    since: u64,
    /// The server on this connection gets all of it.
    carried: bool,
}

/// An accepted step. It may wait, be asked about or run only until it is dead.
struct Step {
    ask: u64,
    dead: bool,
    asked_about: bool,
    under_way: bool,
    released: bool,
    reported: bool,
}

#[derive(Default)]
pub struct Asks {
    now: u64,
    pub epoch: u64,
    /// The request with number `n` is at `n - 1`.
    asks: Vec<Ask>,
    pub speaking: Option<u64>,
    /// A task ended with this number while the person was still saying it.
    held: Option<u64>,
    task: Option<(String, u64, u64)>,
    replaced: HashSet<String>,
    steps: HashMap<String, Step>,
    /// The step whose target was read last.
    looked_at: String,
    seen_ids: HashSet<String>,
    silence: u64,
    pub offline: bool,
    linked: bool,
    question: bool,
    takeover: bool,
}

impl Asks {
    pub fn new() -> Self {
        Self { epoch: 1, ..Self::default() }
    }

    pub fn newest(&self) -> u64 {
        self.asks.len() as u64
    }

    pub fn is_open(&self) -> bool {
        self.speaking.is_some() || self.asks.iter().any(|a| !a.settled)
    }

    pub fn wants_screen(&self) -> bool {
        self.is_open() && !self.offline
    }

    pub fn may_run(&self, id: &str) -> bool {
        self.wants_screen() && self.steps.get(id).is_some_and(|s| !s.dead)
    }

    fn is_unsettled(&self, ask: Option<u64>) -> bool {
        ask.and_then(|n| n.checked_sub(1)).and_then(|at| self.asks.get(at as usize)).is_some_and(|a| !a.settled)
    }

    fn silence_counts(&self) -> bool {
        self.wants_screen() && self.speaking.is_none() && !self.question && !self.takeover
    }

    fn settle(&mut self, which: impl Fn(u64, &Ask) -> bool) {
        for (at, ask) in self.asks.iter_mut().enumerate() {
            ask.settled |= which(at as u64 + 1, ask);
        }
        self.kill_settled();
    }

    /// The server or the connection is gone, so words that were under way are lost as well.
    fn lose(&mut self, which: impl Fn(u64, &Ask) -> bool) {
        for (at, ask) in self.asks.iter_mut().enumerate() {
            ask.settled |= which(at as u64 + 1, ask);
        }
        if self.speaking.is_some() && !self.is_unsettled(self.speaking) {
            self.stop_speaking();
        }
        self.kill_settled();
    }

    fn kill(&mut self, which: impl Fn(&Step) -> bool) {
        self.steps.values_mut().for_each(|s| s.dead |= which(s));
    }

    fn kill_settled(&mut self) {
        let asks = &self.asks;
        self.steps.values_mut().for_each(|s| s.dead |= asks[s.ask as usize - 1].settled);
    }

    /// No dead step may wait, be asked about or run.
    fn check_the_dead(&self) -> Result<(), String> {
        for (id, step) in self.steps.iter().filter(|(_, s)| s.dead) {
            if step.asked_about {
                return Err(format!("{id} is over and still asked about"));
            }
            if step.under_way && !step.released {
                return Err(format!("{id} is over and still runs"));
            }
            if !step.under_way && !step.reported && !self.offline {
                return Err(format!("{id} is over and still waits"));
            }
        }
        Ok(())
    }

    fn follow_step(&mut self, effect: &Value) {
        let name = effect["effect"].as_str().unwrap();
        if name == "approval_hide" {
            self.steps.values_mut().for_each(|s| s.asked_about = false);
        }
        if name == "release_all" {
            self.steps.values_mut().for_each(|s| s.released = true);
        }
        let shown = (name == "approval_show").then(|| self.looked_at.clone());
        let id = shown.as_deref().or(effect["id"].as_str()).or(effect["payload"]["id"].as_str());
        let Some((id, step)) = id.and_then(|id| Some((id.to_owned(), self.steps.get_mut(id)?))) else { return };
        match name {
            "check_target" => self.looked_at = id,
            "approval_show" => step.asked_about = true,
            "perform" => (step.under_way, step.released) = (true, false),
            "send" => (step.under_way, step.reported) = (false, true),
            _ => {}
        }
    }

    fn make(&mut self, said: bool, carried: bool) {
        self.silence = if self.is_open() { self.silence.min(IDLE - WAIT) } else { 0 };
        let said = said.then_some(self.now);
        self.asks.push(Ask { settled: false, answered: false, said, since: self.now, carried });
    }

    fn stop_speaking(&mut self) {
        if let Some(n) = self.speaking.take() {
            self.asks[n as usize - 1].said = Some(self.now);
        }
        if let Some(k) = self.held.take() {
            self.settle(|n, _| n <= k);
        }
        self.kill_settled();
    }

    pub fn before(&mut self, event: &Value, now: u64) {
        if self.silence_counts() {
            self.silence += now - self.now;
        }
        self.now = now;
        let silent = self.silence_counts() && self.silence >= IDLE;
        let name = event["event"].as_str().unwrap();
        if !self.offline {
            self.settle(|_, a| !a.answered && a.said.is_some_and(|said| now >= said + WAIT));
        }
        if name == "connection" {
            self.connection(event["up"] == true);
            if silent {
                self.lose(|_, _| true);
            }
            return;
        }
        if !self.offline && silent {
            self.lose(|_, _| true);
        }
        match name {
            "stop" => {
                self.lose(|_, _| true);
                (self.task, self.takeover) = (None, false);
                self.replaced.clear();
            }
            "typed" => self.make(true, true),
            "resume" => self.make(true, !self.offline),
            "speech" if event["state"] == "started" => {
                self.make(false, !self.offline);
                self.stop_speaking();
                self.speaking = Some(self.newest());
            }
            "speech" if event["state"] == "ended" => self.stop_speaking(),
            "performed" => {
                if let Some(step) = event["id"].as_str().and_then(|id| self.steps.get_mut(id)) {
                    (step.reported, step.under_way) = (step.reported || step.under_way, false);
                }
            }
            "ready" if event["message"]["resumed"] != true => {
                self.replaced.extend(self.task.take().map(|t| t.0));
                self.kill(|_| true);
                self.lose(|_, a| !a.carried);
            }
            "task" => self.read_task(&event["message"]),
            _ => {}
        }
    }

    fn connection(&mut self, up: bool) {
        if !self.offline && (!up || self.linked) {
            (self.offline, self.takeover, self.question) = (true, false, false);
            self.kill(|_| true);
            for ask in &mut self.asks {
                (ask.since, ask.carried) = (self.now, false);
            }
        }
        if up {
            let now = self.now;
            if self.offline {
                self.lose(|_, a| now > a.since + IDLE);
            }
            (self.offline, self.linked, self.silence) = (false, true, 0);
            self.asks.iter_mut().for_each(|a| a.said = a.said.map(|_| now));
        }
    }

    /// Whether the message counts at all. If so, the server is there.
    fn counts(&mut self, message: &Value) -> bool {
        let counts = !self.offline && message["epoch"] == self.epoch && self.is_unsettled(message["ask"].as_u64());
        if counts {
            self.silence = 0;
        }
        counts
    }

    fn answer(&mut self, ask: u64) {
        self.asks.iter_mut().take(ask as usize).for_each(|a| a.answered = true);
    }

    fn read_task(&mut self, message: &Value) {
        if !self.counts(message) {
            return;
        }
        let (name, rev) = (message["task"].as_str().unwrap(), message["rev"].as_u64().unwrap());
        let (state, ask) = (message["state"].as_str().unwrap(), message["ask"].as_u64().unwrap());
        if state != "listening" {
            self.answer(ask);
        }
        let current = self.task.clone().filter(|t| t.0 == name);
        match state {
            "ignored" => self.settle(|n, _| n == ask),
            "done" | "failed" => {
                if current.as_ref().is_some_and(|t| rev < t.1) {
                    return;
                }
                if let Some(t) = current.filter(|t| rev > t.1) {
                    self.change(name, rev, t.2);
                }
                self.kill(|s| s.ask <= ask);
                if self.speaking == Some(ask) {
                    self.held = Some(ask);
                } else {
                    self.settle(|n, _| n <= ask);
                }
            }
            _ => {
                let takes_over = !self.replaced.contains(name) && self.task.as_ref().is_none_or(|t| ask >= t.2);
                match current {
                    Some(t) if rev < t.1 => {}
                    Some(t) if rev == t.1 => self.task = Some((t.0, rev, ask)),
                    Some(_) => self.change(name, rev, ask),
                    None if takes_over => {
                        self.replaced.extend(self.task.take().map(|t| t.0));
                        self.change(name, rev, ask);
                    }
                    None => {}
                }
            }
        }
    }

    /// Another version of the task, or another task. Whatever was planned so far is over.
    fn change(&mut self, name: &str, rev: u64, ask: u64) {
        self.task = Some((name.into(), rev, ask));
        self.held = None;
        self.kill(|_| true);
    }

    /// Learns what only the effects can tell. Returns what the core got wrong about a proposed action.
    pub fn after(&mut self, event: &Value, effects: &[Value]) -> Result<(), String> {
        if event["event"] == "action" {
            self.read_action(&event["message"], effects)?;
        }
        for effect in effects {
            match (effect["effect"].as_str().unwrap(), effect["payload"]["event"].as_str()) {
                ("approval_show", _) => self.question = true,
                ("approval_hide", _) => self.question = false,
                ("epoch", _) => self.epoch = effect["epoch"].as_u64().unwrap(),
                (_, Some("takeover")) => self.takeover = true,
                (_, Some("resume")) => self.takeover = false,
                _ => {}
            }
            self.follow_step(effect);
        }
        self.check_the_dead()
    }

    fn read_action(&mut self, message: &Value, effects: &[Value]) -> Result<(), String> {
        let id = message["id"].as_str().unwrap();
        if self.offline {
            return Ok(());
        }
        let (rev, ask) = (message["rev"].as_u64().unwrap(), message["ask"].as_u64());
        let readable = message["kind"] != "explode";
        let counts = readable && self.counts(message);
        if counts {
            self.answer(ask.unwrap());
        }
        let is_new = self.seen_ids.insert(id.into());
        let current = self.task.clone().filter(|t| message["task"] == *t.0);
        let is_over = |t: &(String, u64, u64)| rev == t.1 && self.held.is_some() && ask <= self.held;
        let allowed = counts && current.as_ref().is_some_and(|t| rev >= t.1 && !is_over(t));
        let result = effects.iter().find(|e| e["track"] == "maximus.result" && e["payload"]["id"] == id);
        let status = result.map_or("", |r| r["payload"]["status"].as_str().unwrap());
        let reason = result.map_or("", |r| r["payload"]["reason"].as_str().unwrap_or_default());
        let accepted = is_new && ["", "done"].contains(&status);
        let turned_down =
            ["old_epoch", "no_request", "old_request", "unknown_task", "old_rev", "task_finished"].contains(&reason);
        if accepted && !allowed {
            return Err(format!("{id} was accepted"));
        }
        if is_new && allowed && turned_down {
            return Err(format!("{id} was turned down: {reason}"));
        }
        if accepted {
            let (name, known, newest) = current.unwrap();
            if rev > known {
                self.change(&name, rev, newest);
            }
            self.steps.insert(
                id.into(),
                Step {
                    ask: ask.unwrap(),
                    dead: false,
                    asked_about: false,
                    under_way: false,
                    released: false,
                    reported: false,
                },
            );
        }
        Ok(())
    }
}
