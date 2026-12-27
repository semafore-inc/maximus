//! A small driver that talks to the core the way the app does.
#![allow(dead_code)]

pub mod asks;
pub mod live;

use maximus_core::Core;
use serde_json::{Value, json};

pub struct App {
    pub core: Core,
    pub now: u64,
    /// The newest request, as a server that keeps up would know it.
    pub ask: u64,
    /// The number of the latest `check_target`.
    pub check: u64,
}

pub fn names(effects: &[Value]) -> Vec<String> {
    effects.iter().map(|e| e["effect"].as_str().unwrap().to_owned()).collect()
}

pub fn find<'a>(effects: &'a [Value], name: &str) -> Option<&'a Value> {
    effects.iter().find(|e| e["effect"] == name)
}

pub fn has(effects: &[Value], name: &str) -> bool {
    find(effects, name).is_some()
}

/// `(id, status, reason)` of every result that was sent.
pub fn results(effects: &[Value]) -> Vec<(String, String, String)> {
    let text = |v: &Value| v.as_str().unwrap_or_default().to_owned();
    effects
        .iter()
        .filter(|e| e["track"] == "maximus.result")
        .map(|e| &e["payload"])
        .map(|p| (text(&p["id"]), text(&p["status"]), text(&p["reason"])))
        .collect()
}

pub fn controls(effects: &[Value]) -> Vec<(String, u64)> {
    effects
        .iter()
        .filter(|e| e["track"] == "maximus.control")
        .map(|e| (e["payload"]["event"].as_str().unwrap().to_owned(), e["payload"]["epoch"].as_u64().unwrap()))
        .collect()
}

pub fn merged(base: Value, extra: &Value) -> Value {
    let mut out = base;
    for (name, value) in extra.as_object().unwrap() {
        out[name] = value.clone();
    }
    out
}

impl App {
    /// With an app that does all that the contract asks for.
    pub fn new() -> Self {
        let core = Core::new(&json!({"tells":["cut","front","around"]}).to_string());
        Self { core, now: 0, ask: 0, check: 0 }
    }

    /// A core that is working on task `t`, version 1.
    pub fn working() -> Self {
        let mut app = Self::new();
        app.typed("please");
        app.task(1, 1, "working");
        app
    }

    pub fn at(&mut self, now: u64, event: Value) -> Vec<Value> {
        self.now = now;
        let effects: Vec<Value> = serde_json::from_str(&self.core.handle(&event.to_string(), now)).unwrap();
        self.ask = effects.iter().filter_map(|e| e["payload"]["ask"].as_u64()).max().unwrap_or(self.ask);
        self.check = effects.iter().filter_map(|e| e["check"].as_u64()).max().unwrap_or(self.check);
        effects
    }

    pub fn send(&mut self, event: Value) -> Vec<Value> {
        self.at(self.now + 1, event)
    }

    /// Ticks whenever the core asked to be woken, until it asks for nothing more. Returns every effect.
    pub fn wait(&mut self) -> Vec<Value> {
        let mut all = self.event("tick");
        let wake = |effects: &[Value]| effects.iter().filter_map(|e| e["at_ms"].as_u64()).min();
        let mut next = wake(&all);
        while let Some(at) = next {
            let effects = self.at(at, json!({"event":"tick"}));
            next = wake(&effects);
            all.extend(effects);
        }
        all
    }

    pub fn event(&mut self, name: &str) -> Vec<Value> {
        self.send(json!({"event": name}))
    }

    pub fn typed(&mut self, text: &str) -> Vec<Value> {
        self.send(json!({"event":"typed","text":text}))
    }

    pub fn task(&mut self, epoch: u64, rev: u64, state: &str) -> Vec<Value> {
        self.send(json!({"event":"task","message":
            {"v":1,"epoch":epoch,"task":"t","rev":rev,"ask":self.ask,"state":state,"title":"Chart"}}))
    }

    pub fn act(&mut self, id: &str, extra: Value) -> Vec<Value> {
        let base = json!({"v":1,"epoch":1,"task":"t","rev":1,"ask":self.ask,"id":id,"frame":1,"display":1,
            "kind":"click","x":5,"y":5,"target":{}});
        self.send(json!({"event":"action","message":merged(base, &extra)}))
    }

    pub fn seen(&mut self, id: &str, label: &str, extra: Value) -> Vec<Value> {
        let base = json!({"event":"target_checked","id":id,"check":self.check,"found":true,"label":label,
            "element":"one","role":"button","secure":false,"app":"Numbers"});
        self.send(merged(base, &extra))
    }

    /// Answers the look for an app to open.
    pub fn located(&mut self, id: &str, app: &str, bundle: Value) -> Vec<Value> {
        self.send(json!({"event":"target_checked","id":id,"check":self.check,"found":true,"element":"an app","app":app,"bundle":bundle}))
    }

    pub fn done(&mut self, id: &str) -> Vec<Value> {
        self.send(json!({"event":"performed","id":id,"ok":true}))
    }

    pub fn answer(&mut self, shown: &Value, yes: bool) -> Vec<Value> {
        self.send(json!({"event":"approval","approval":shown["approval"],"digest":shown["digest"],"yes":yes}))
    }
}

pub fn ended(id: &str, status: &str, reason: &str) -> (String, String, String) {
    (id.into(), status.into(), reason.into())
}

/// Brings `a` up to its approval and returns what was shown.
pub fn asking(app: &mut App) -> Value {
    app.act("a", json!({}));
    let effects = app.seen("a", "Send", json!({"app":"Mail"}));
    find(&effects, "approval_show").expect("an approval").clone()
}

pub fn screen_goes_off(effects: &[Value]) -> bool {
    find(effects, "capture").is_some_and(|c| c["on"] == false)
}

pub fn task_for(app: &mut App, name: &str, rev: u64, ask: Value, state: &str) -> Vec<Value> {
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":name,"rev":rev,"ask":ask,"state":state}}))
}

/// A long text is being typed as `a`.
pub fn typing() -> App {
    let mut app = App::working();
    app.act("a", json!({"kind":"type","text":"x".repeat(20_000)}));
    assert!(has(&app.seen("a", "Title", json!({"role":"text field"})), "perform"));
    app
}

/// Steps wait for so long after somebody spoke up.
pub const VOICE_HOLD_MS: u64 = 1_500;
/// How long new voices can hold one step in all.
pub const LONGEST_HOLD_MS: u64 = 4_000;

/// Speech that was not meant for Maximus.
pub fn noise(app: &mut App) {
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
}
