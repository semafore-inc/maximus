//! Random and hostile event sequences, checked by a separate, simpler reading of the rules.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicU64, Ordering};

use common::{App, merged};
use maximus_core::Core;
use proptest::prelude::*;
use serde_json::{Value, json};

/// Controls that matter, controls that are harmless, and ones that must never be touched.
const MATTERS: [&str; 6] = ["Send", "Buy now", "Delete", "Löschen", "Frobnicate", ""];
const HARMLESS: [&str; 3] = ["Bar", "Bold", "Next page"];

const ANSWER_WAIT: u64 = 10_000;
const LONGEST_SILENCE: u64 = 60_000;

/// Watches everything that goes in and comes out. Where it cannot tell whether the core accepted a message, it takes
/// the side that keeps the request open, so that it never blames the core wrongly.
#[derive(Default)]
struct Witness {
    now: u64,
    epoch: u64,
    /// The person asked, and nothing closed the request since.
    open: bool,
    /// The newest request, the first one of those that are open together, and the newest one a new server knows.
    ask: u64,
    opened: u64,
    fresh: Option<u64>,
    speaking: bool,
    answered: bool,
    asked_at: u64,
    silence: u64,
    finished: Option<u64>,
    /// A task may be unfinished, so noise and a missing answer need not close the request.
    maybe_busy: bool,
    maybe_reopens: bool,
    /// When the connection was lost, or when the person last asked since.
    gone_since: u64,
    /// After a server forgot, its old task no longer counts.
    forgot: bool,
    question: bool,
    takeover: bool,
    offline: bool,
    linked: bool,
    last_input: Option<u64>,
    /// The newest picture since the connection came up.
    frame: u64,
    /// The request each action was first proposed for.
    proposed: HashMap<String, Option<u64>>,
    performed: HashSet<String>,
    under_way: Option<String>,
    /// Digest and id of every question, and the ids that got a yes since.
    asked: HashMap<String, (String, String)>,
    agreed: HashMap<String, String>,
    questioned: HashSet<String>,
    /// What the app last reported for each id.
    read: HashMap<String, Value>,
    /// The number of the latest look.
    look: u64,
    seeing: bool,
}

impl Witness {
    fn new() -> Self {
        Self { epoch: 1, ..Self::default() }
    }

    fn may_be_silent(&self) -> bool {
        self.offline || !self.open || self.speaking || self.question || self.takeover
    }

    fn ask_for_something(&mut self) {
        self.ask += 1;
        if self.open {
            let latest = if self.maybe_reopens { 0 } else { LONGEST_SILENCE - ANSWER_WAIT };
            self.silence = self.silence.min(latest);
        } else {
            (self.opened, self.silence, self.maybe_busy) = (self.ask, 0, false);
        }
        (self.open, self.answered, self.asked_at, self.gone_since) = (true, false, self.now, self.now);
        self.fresh = (!self.offline).then_some(self.ask);
    }

    fn speak(&mut self) {
        self.speaking = true;
        self.agreed.clear();
    }

    fn lose(&mut self) {
        (self.offline, self.fresh, self.takeover, self.question) = (true, None, false, false);
        (self.frame, self.gone_since) = (0, self.now);
    }

    fn is_about_this(&self, message: &Value) -> bool {
        let ask = message["ask"].as_u64();
        !self.offline
            && self.open
            && message["epoch"] == self.epoch
            && ask.is_some_and(|ask| ask >= self.opened && ask <= self.ask)
    }

    fn before(&mut self, event: &Value, now: u64) {
        if !self.may_be_silent() {
            self.silence += now - self.now;
        }
        self.now = now;
        let name = event["event"].as_str().unwrap_or_default();
        let overdue = !self.offline && !self.speaking && now >= self.asked_at + ANSWER_WAIT;
        let unanswered = overdue && !self.answered && !self.maybe_busy && name != "connection";
        // It may have closed just before this event opens it again, and the silence then starts anew.
        // After a server forgot, the core may also have turned down what looked like an answer.
        self.maybe_reopens = overdue && (self.forgot || !self.answered);
        if unanswered || (!self.may_be_silent() && self.silence >= LONGEST_SILENCE) {
            self.open = false;
        }
        match name {
            "stop" => (self.open, self.speaking, self.forgot, self.last_input) = (false, false, false, None),
            "resume" => {
                self.ask_for_something();
                self.last_input = None;
            }
            "typed" => {
                self.ask_for_something();
                self.fresh = Some(self.ask);
            }
            "speech" => self.hear(event["state"].as_str().unwrap()),
            "connection" => {
                if !self.offline && (event["up"] != true || self.linked) {
                    self.lose();
                }
                if event["up"] == true {
                    self.open &= !self.offline || now <= self.gone_since + LONGEST_SILENCE;
                    (self.offline, self.linked, self.silence, self.asked_at) = (false, true, 0, now);
                }
            }
            "ready" if event["message"]["resumed"] != true => {
                self.forgot = true;
                self.open &= self.fresh == Some(self.ask);
                self.opened = self.ask;
            }
            "task" => self.read_task(&event["message"]),
            "action" if !self.offline => {
                let message = &event["message"];
                if self.is_about_this(message) {
                    (self.silence, self.maybe_busy) = (0, true);
                }
                let id = message["id"].as_str().unwrap().to_owned();
                self.proposed.entry(id).or_insert(message["ask"].as_u64());
            }
            "frame" if !self.offline => self.frame = self.frame.max(event["frame"].as_u64().unwrap()),
            "user_input" => self.last_input = Some(now),
            "target_checked" => {
                self.read.insert(event["id"].as_str().unwrap_or_default().into(), event.clone());
            }
            "approval" if event["yes"] == true => {
                let name = event["approval"].as_str().unwrap_or_default();
                if let Some((id, digest)) = self.asked.get(name).filter(|(_, d)| event["digest"] == **d) {
                    self.agreed.insert(id.clone(), digest.clone());
                    self.last_input = None;
                }
            }
            "performed" if self.under_way.as_deref() == event["id"].as_str() => self.under_way = None,
            _ => {}
        }
    }

    fn hear(&mut self, state: &str) {
        match state {
            "started" => {
                self.ask_for_something();
                self.speak();
            }
            "ended" => {
                self.speaking = false;
                if !self.answered {
                    self.asked_at = self.now;
                }
                self.open &= self.finished != Some(self.ask);
            }
            _ => {}
        }
    }

    fn read_task(&mut self, message: &Value) {
        if !self.is_about_this(message) {
            return;
        }
        self.silence = 0;
        let state = message["state"].as_str().unwrap();
        self.maybe_busy |= ["working", "asking"].contains(&state);
        let ends = ["done", "failed", "ignored"].contains(&state);
        if !ends {
            // A task that goes on keeps the request open, even one for an earlier part of it.
            self.finished = None;
        }
        if message["ask"] != self.ask {
            return;
        }
        self.answered |= state != "listening";
        // The newest version of the task is 3, so that one always counts.
        let counts = if state == "ignored" { !self.maybe_busy } else { message["rev"] == 3 && !self.forgot };
        if ends && counts {
            self.finished = Some(self.ask);
            self.open &= self.speaking;
        }
    }

    fn after(&mut self, event: &Value, effects: &[Value], now: u64) -> Result<(), TestCaseError> {
        if event["event"] == "stop" {
            prop_assert_eq!(&effects[0]["effect"], "release_all");
        }
        for effect in effects {
            match effect["effect"].as_str().unwrap() {
                "perform" => self.check_perform(effect, event, now)?,
                "release_all" => self.under_way = None,
                "check_target" => {
                    let look = effect["check"].as_u64().unwrap();
                    prop_assert!(look > self.look);
                    self.look = look;
                }
                "approval_show" => {
                    let text = |name: &str| effect[name].as_str().unwrap().to_owned();
                    let id = event["id"].as_str().unwrap().to_owned();
                    prop_assert!(!self.offline && self.open && !self.speaking);
                    self.question = true;
                    self.agreed.remove(&id);
                    self.questioned.insert(id.clone());
                    self.asked.insert(text("approval"), (id, text("digest")));
                }
                "approval_hide" => self.question = false,
                "send" => {
                    prop_assert!(!self.offline, "sent while offline");
                    match effect["payload"]["event"].as_str() {
                        Some("stop") => {
                            let epoch = effect["payload"]["epoch"].as_u64().unwrap();
                            prop_assert!(epoch > self.epoch);
                            (self.epoch, self.takeover) = (epoch, false);
                        }
                        Some("takeover") => self.takeover = true,
                        Some("resume") => self.takeover = false,
                        _ => {}
                    }
                }
                "capture" => {
                    self.seeing = effect["on"] == true;
                    // The core closed it for a reason that the witness could not be sure of.
                    self.open &= self.seeing || self.offline;
                }
                _ => {}
            }
        }
        prop_assert!(!self.seeing || (!self.offline && self.open), "the screen is on without a request");
        Ok(())
    }

    fn check_perform(&mut self, effect: &Value, event: &Value, now: u64) -> Result<(), TestCaseError> {
        PERFORMED.fetch_add(1, Ordering::Relaxed);
        let id = effect["id"].as_str().unwrap().to_owned();
        let action = &effect["action"];
        prop_assert!(self.open, "input without a request");
        prop_assert!(!self.offline, "input while offline");
        prop_assert!(self.last_input.is_none_or(|at| now >= at + 1500), "input while the person was busy");
        prop_assert!(action["epoch"] == self.epoch, "old epoch");
        prop_assert!(self.proposed[&id].is_some_and(|ask| ask >= self.opened), "work from a closed request");
        prop_assert!(self.under_way.is_none(), "two at a time");
        prop_assert!(self.performed.insert(id.clone()), "{} ran twice", id);
        self.under_way = Some(id.clone());
        prop_assert!(event["event"] == "target_checked" && event["id"] == *id, "not checked just before");
        let read = &self.read[&id];
        prop_assert_eq!(&event["check"], self.look, "not the latest look");
        prop_assert!(read["app"] != "Maximus" && read["app"] != "System Settings");
        let label = read["label"].as_str().unwrap_or_default();
        let is_return = action["kind"] == "key" && action["keys"].as_array().unwrap().contains(&json!("return"));
        let breaks = action["kind"] == "type" && action["text"].as_str().unwrap().contains(['\n', '\r']);
        let opens_unknown = action["kind"] == "open_app" && !read["bundle"].is_string();
        prop_assert!(action["kind"] == "open_app" || read["secure"] == false);
        // A click in a text field only puts the cursor there. A link may have any name, as long as it has one.
        let role = read["role"].as_str().unwrap_or_default();
        let presses =
            action["kind"] == "click" && !role.starts_with("text") && !(role == "link" && label == "Frobnicate");
        let matters = is_return || breaks || opens_unknown || (presses && MATTERS.contains(&label));
        if matters || self.questioned.contains(&id) {
            prop_assert!(self.agreed.remove(&id).is_some(), "{} ran without a yes: {}", id, effect);
        }
        Ok(())
    }
}

/// How often something ran in all of the random stories. Without it, a story in which nothing can run looks fine.
static PERFORMED: AtomicU64 = AtomicU64::new(0);

fn id() -> impl Strategy<Value = String> {
    (0..60u8).prop_map(|n| format!("a{n}"))
}

fn action() -> impl Strategy<Value = Value> {
    let kind = prop_oneof![
        4 => Just(json!({"kind":"click","x":1,"y":1,"target":{}})),
        1 => Just(json!({"kind":"key","keys":["cmd","return"]})),
        1 => Just(json!({"kind":"key","keys":["Enter"]})),
        1 => Just(json!({"kind":"type","text":"hi\n","target":{}})),
        1 => Just(json!({"kind":"type","text":"hi","target":{}})),
        1 => Just(json!({"kind":"open_app","app":"Notes"})),
        1 => Just(json!({"kind":"note","text":"n"})),
        1 => Just(json!({"kind":"explode"})),
    ];
    (id(), kind, 1..4u64, 1..4u64, 0..6u64, any::<bool>(), any::<bool>(), 0..6u64).prop_map(
        |(id, kind, epoch, rev, frame, partial, clear, ask)| {
            let base = json!({"v":1,"epoch":epoch,"task":"t","rev":rev,"ask":ask,"id":id,"frame":frame,"display":1,
                "from_partial":partial,"clause_clear":clear,"approved":true,"level":"show"});
            json!({"event":"action","message":merged(base, &kind)})
        },
    )
}

fn checked() -> impl Strategy<Value = Value> {
    let label = prop_oneof![prop::sample::select(&HARMLESS[..]), prop::sample::select(&MATTERS[..])];
    let role = prop::sample::select(vec!["button", "link", "text field", "text area", "menu item"]);
    let app = prop::sample::select(vec!["Numbers", "Mail", "Slack", "Maximus", "System Settings"]);
    let secure = prop_oneof![8 => Just(json!(false)), 1 => Just(json!(true)), 1 => Just(Value::Null)];
    let check = prop_oneof![4 => (0..6u64).prop_map(Value::from), 1 => Just(Value::Null)];
    (id(), label, role, app, secure, prop::bool::weighted(0.9), check).prop_map(|(id, label, role, app, secure, found, check)| {
        json!({"event":"target_checked","id":id,"check":check,"found":found,"label":label,"role":role,"app":app,"secure":secure})
    })
}

/// One thing that happens. `Reply` stands for the app answering whatever the core asked last.
#[derive(Clone, Debug)]
enum Move {
    Event(Value),
    /// A server that keeps up: it knows the epoch, the task, the newest picture and the newest request.
    Propose(Value),
    /// What such a server says about the task. It may also be one request behind.
    Tell {
        state: &'static str,
        behind: bool,
    },
    Reply {
        label: &'static str,
        ok: bool,
    },
    Answer(bool),
}

fn a_move() -> impl Strategy<Value = Move> {
    let label = prop_oneof![prop::sample::select(&HARMLESS[..]), prop::sample::select(&MATTERS[..])];
    let state = || {
        let ends = prop::sample::select(vec!["done", "failed", "ignored"]);
        prop_oneof![8 => Just("working"), 1 => Just("asking"), 1 => Just("listening"), 1 => ends]
    };
    let task = (1..4u64, 1..4u64, 0..6u64, state()).prop_map(|(epoch, rev, ask, state)| {
        json!({"event":"task","message":{"v":1,"epoch":epoch,"task":"t","rev":rev,"ask":ask,"state":state}})
    });
    let speech = prop::sample::select(vec!["started", "partial", "ended", "ended", "ended"])
        .prop_map(|s| json!({"event":"speech","state":s}));
    prop_oneof![
        4 => action().prop_map(Move::Event),
        20 => action().prop_map(Move::Propose),
        24 => (label, prop::bool::weighted(0.8)).prop_map(|(label, ok)| Move::Reply { label, ok }),
        6 => prop::bool::weighted(0.8).prop_map(Move::Answer),
        2 => checked().prop_map(Move::Event),
        1 => task.prop_map(Move::Event),
        8 => (state(), prop::bool::weighted(0.2)).prop_map(|(state, behind)| Move::Tell { state, behind }),
        3 => speech.prop_map(Move::Event),
        1 => Just(Move::Event(json!({"event":"stop"}))),
        1 => Just(Move::Event(json!({"event":"resume"}))),
        3 => Just(Move::Event(json!({"event":"typed","text":"more"}))),
        1 => prop::bool::weighted(0.7).prop_map(|r| Move::Event(json!({"event":"ready","message":{"v":1,"resumed":r}}))),
        1 => Just(Move::Event(json!({"event":"user_input","source":"mouse"}))),
        2 => prop::bool::weighted(0.7).prop_map(|up| Move::Event(json!({"event":"connection","up":up}))),
        4 => (0..6u64).prop_map(|f| Move::Event(json!({"event":"frame","frame":f,"display":1}))),
        5 => Just(Move::Event(json!({"event":"tick"}))),
        1 => id().prop_map(|id| Move::Event(json!({"event":"performed","id":id,"ok":true}))),
        1 => Just(Move::Event(json!({"event":"approval","approval":"ap1","digest":"x","yes":true}))),
    ]
}

/// The app's honest answer to the newest open request, or nothing.
fn to_event(a_move: Move, open: &Value, looked: &Value, witness: &Witness) -> Option<Value> {
    let (epoch, ask) = (witness.epoch, witness.ask);
    match (a_move, open["effect"].as_str()) {
        (Move::Tell { state, behind }, _) => Some(json!({"event":"task","message":{"v":1,"epoch":epoch,"task":"t",
            "rev":3,"ask":ask.saturating_sub(u64::from(behind)),"state":state}})),
        (Move::Propose(mut event), _) => {
            let good = json!({"epoch":epoch,"rev":3,"ask":ask,"frame":witness.frame,"from_partial":false});
            event["message"] = merged(event["message"].clone(), &good);
            Some(event)
        }
        (Move::Event(event), _) => Some(event),
        // While a question is open, the app sometimes notices that the control changed.
        (Move::Reply { label, ok }, Some(asks)) if asks == "check_target" || (asks == "approval_show" && !ok) => {
            Some(json!({"event":"target_checked","id":looked["id"],"check":looked["check"],"found":true,
                "label":label,"role":"button","app":"Mail","bundle":"com.apple.mail","secure":false}))
        }
        (Move::Reply { ok, .. }, Some("perform")) => Some(json!({"event":"performed","id":open["id"],"ok":ok})),
        (Move::Answer(yes), Some("approval_show")) => {
            Some(json!({"event":"approval","approval":open["approval"],"digest":open["digest"],"yes":yes}))
        }
        _ => None,
    }
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 1500, failure_persistence: None, ..ProptestConfig::default() })]

    fn stories_keep_the_rules(
        moves in prop::collection::vec((a_move(), prop_oneof![20 => 0..50u64, 4 => 0..3_000u64, 1 => 0..90_000u64]), 1..200)
    ) {
        let (mut app, mut witness, mut open, mut looked) = (App::new(), Witness::new(), Value::Null, Value::Null);
        // Most stories start with a person who asked and a server that understood.
        for start in [json!({"event":"typed","text":"please"}), json!({"event":"task","message":
            {"v":1,"epoch":1,"task":"t","rev":3,"ask":1,"state":"working"}}), json!({"event":"frame","frame":5,"display":1})] {
            witness.before(&start, 0);
            let effects = app.at(0, start.clone());
            witness.after(&start, &effects, 0)?;
        }
        for (a_move, wait) in moves {
            let Some(event) = to_event(a_move, &open, &looked, &witness) else { continue };
            let now = app.now + wait;
            witness.before(&event, now);
            let effects = app.at(now, event.clone());
            witness.after(&event, &effects, now)?;
            let asks = |e: &&Value| matches!(e["effect"].as_str(), Some("check_target" | "perform" | "approval_show"));
            if let Some(newest) = effects.iter().rfind(asks) {
                open = newest.clone();
            }
            if let Some(look) = effects.iter().rfind(|e| e["effect"] == "check_target") {
                looked = look.clone();
            }
        }
        // The person lets go and the server says nothing more. The screen must not stay on.
        let mut last = vec![json!({"event":"speech","state":"ended"})];
        if open["effect"] == "approval_show" {
            last.push(json!({"event":"approval","approval":open["approval"],"digest":open["digest"],"yes":false}));
        }
        for event in last {
            witness.before(&event, app.now + 1);
            let effects = app.send(event.clone());
            witness.after(&event, &effects, app.now)?;
        }
        let start = app.now;
        if let Some(screen) = app.wait().iter().rfind(|e| e["effect"] == "capture") {
            witness.seeing = screen["on"] == true;
        }
        prop_assert!(!witness.seeing, "the screen stayed on");
        prop_assert!(app.now <= start + 600_000, "the screen stayed on too long");
    }

    #[test]
    fn any_text_is_survived(texts in prop::collection::vec(".*", 0..20), times in prop::collection::vec(any::<u64>(), 20)) {
        let mut core = Core::new(texts.first().map_or("", |t| t));
        for (text, now) in texts.iter().zip(times) {
            prop_assert_eq!(core.handle(text, now), "[]");
        }
    }

    #[test]
    fn any_shape_is_survived(events in prop::collection::vec(odd_event(), 1..40), times in prop::collection::vec(any::<u64>(), 40)) {
        let mut core = Core::new("{}");
        for (event, now) in events.iter().zip(times) {
            let effects: Vec<Value> = serde_json::from_str(&core.handle(&event.to_string(), now)).unwrap();
            // Nothing here holds together well enough to be an approved step.
            for effect in effects.iter().filter(|e| e["effect"] == "perform") {
                prop_assert_eq!(&effect["action"]["kind"], "open_app");
            }
        }
    }
}

#[test]
fn the_rules_hold_for_any_order_of_events() {
    stories_keep_the_rules();
    let performed = PERFORMED.load(Ordering::Relaxed);
    println!("{performed} actions ran");
    assert!(performed > 500, "the stories did too little: {performed} actions ran");
}

fn odd_value() -> impl Strategy<Value = Value> {
    let leaf = prop_oneof![
        Just(Value::Null),
        any::<bool>().prop_map(Value::from),
        any::<i64>().prop_map(Value::from),
        any::<u64>().prop_map(Value::from),
        any::<f64>().prop_map(Value::from),
        ".{0,12}".prop_map(Value::from),
        prop::sample::select(vec!["t", "a", "click", "key", "type", "drag", "open_app", "working"])
            .prop_map(Value::from),
        Just(json!(1)),
    ];
    leaf.prop_recursive(3, 24, 6, |inner| {
        prop_oneof![
            prop::collection::vec(inner.clone(), 0..5).prop_map(Value::from),
            prop::collection::hash_map(field(), inner, 0..8).prop_map(|m| Value::Object(m.into_iter().collect())),
        ]
    })
}

fn field() -> impl Strategy<Value = String> {
    prop::sample::select(vec![
        "v",
        "epoch",
        "task",
        "rev",
        "ask",
        "state",
        "title",
        "id",
        "frame",
        "display",
        "kind",
        "x",
        "y",
        "x2",
        "y2",
        "dx",
        "dy",
        "text",
        "target",
        "keys",
        "app",
        "ids",
        "label",
        "role",
        "found",
        "secure",
        "to",
        "details",
        "value",
        "window",
        "bundle",
        "own",
        "browser_ui",
        "up",
        "yes",
        "approval",
        "digest",
        "ok",
        "reason",
        "settings",
        "resume_after_ms",
        "check",
    ])
    .prop_map(str::to_owned)
}

fn odd_event() -> impl Strategy<Value = Value> {
    let name = prop::sample::select(vec![
        "task",
        "action",
        "say",
        "target_checked",
        "performed",
        "frame",
        "user_input",
        "speech",
        "stop",
        "resume",
        "escape",
        "approval",
        "connection",
        "settings",
        "tick",
        "other",
    ]);
    let good = json!({"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"id":"a","frame":1,"display":1,"state":"working"});
    (name, prop::collection::hash_map(field(), odd_value(), 0..10), any::<bool>()).prop_map(
        move |(name, fields, mostly_good)| {
            let fields = Value::Object(fields.into_iter().collect());
            let message = if mostly_good { merged(good.clone(), &fields) } else { fields.clone() };
            merged(fields, &json!({"event": name, "message": message}))
        },
    )
}
