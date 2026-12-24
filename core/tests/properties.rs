//! Random and hostile event sequences, checked by a separate, simpler reading of the rules.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use std::collections::{HashMap, HashSet};

use common::{App, merged};
use maximus_core::Core;
use proptest::prelude::*;
use serde_json::{Value, json};

/// Controls that matter, controls that are harmless, and ones that must never be touched.
const MATTERS: [&str; 6] = ["Send", "Buy now", "Delete", "Löschen", "Frobnicate", ""];
const HARMLESS: [&str; 3] = ["Bar", "Bold", "Next page"];

/// Watches everything that goes in and comes out.
#[derive(Default)]
struct Witness {
    epoch: u64,
    /// The person asked, and nothing closed the request since.
    open: bool,
    offline: bool,
    last_input: Option<u64>,
    performed: HashSet<String>,
    under_way: Option<String>,
    /// Digest and id of every question, and the ids that got a yes since.
    asked: HashMap<String, (String, String)>,
    agreed: HashMap<String, String>,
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

    fn before(&mut self, event: &Value, now: u64) {
        match event["event"].as_str().unwrap_or_default() {
            "stop" => self.open = false,
            "resume" => (self.open, self.last_input) = (true, None),
            "speech" if event["state"] == "started" => self.open = true,
            "typed" => self.open = true,
            "connection" => self.offline = event["up"] != true,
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
                    prop_assert!(!self.offline && self.open);
                    self.agreed.remove(&id);
                    self.asked.insert(text("approval"), (id, text("digest")));
                }
                "send" => {
                    prop_assert!(!self.offline, "sent while offline");
                    if effect["payload"]["event"] == "stop" {
                        let epoch = effect["payload"]["epoch"].as_u64().unwrap();
                        prop_assert!(epoch > self.epoch);
                        self.epoch = epoch;
                    }
                }
                "capture" => {
                    self.seeing = effect["on"] == true;
                    prop_assert!(!self.seeing || (!self.offline && self.open));
                }
                _ => {}
            }
        }
        Ok(())
    }

    fn check_perform(&mut self, effect: &Value, event: &Value, now: u64) -> Result<(), TestCaseError> {
        let id = effect["id"].as_str().unwrap().to_owned();
        let action = &effect["action"];
        prop_assert!(self.open, "input without a request");
        prop_assert!(!self.offline, "input while offline");
        prop_assert!(self.last_input.is_none_or(|at| now >= at + 1500), "input while the person was busy");
        prop_assert!(action["epoch"] == self.epoch, "old epoch");
        prop_assert!(self.under_way.is_none(), "two at a time");
        prop_assert!(self.performed.insert(id.clone()), "{} ran twice", id);
        self.under_way = Some(id.clone());
        if action["kind"] == "open_app" {
            return Ok(());
        }
        prop_assert!(event["event"] == "target_checked" && event["id"] == *id, "not checked just before");
        let read = &self.read[&id];
        prop_assert_eq!(&event["check"], self.look, "not the latest look");
        prop_assert_eq!(&read["secure"], false);
        prop_assert!(read["app"] != "Maximus" && read["app"] != "System Settings");
        let label = read["label"].as_str().unwrap_or_default();
        let is_return = action["kind"] == "key" && action["keys"].as_array().unwrap().contains(&json!("return"));
        let breaks = action["kind"] == "type" && action["text"].as_str().unwrap().contains(['\n', '\r']);
        // A click in a text field only puts the cursor there. A link may have any name, as long as it has one.
        let role = read["role"].as_str().unwrap_or_default();
        let presses =
            action["kind"] == "click" && !role.starts_with("text") && !(role == "link" && label == "Frobnicate");
        if is_return || breaks || (presses && MATTERS.contains(&label)) {
            prop_assert!(self.agreed.remove(&id).is_some(), "{} ran without a yes: {}", id, effect);
        }
        Ok(())
    }
}

fn id() -> impl Strategy<Value = String> {
    (0..12u8).prop_map(|n| format!("a{n}"))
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
    (id(), kind, 1..4u64, 1..4u64, 0..6u64, any::<bool>(), any::<bool>()).prop_map(
        |(id, kind, epoch, rev, frame, partial, clear)| {
            let base = json!({"v":1,"epoch":epoch,"task":"t","rev":rev,"id":id,"frame":frame,"display":1,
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
    /// A server that keeps up: it knows the epoch, the task and the newest picture.
    Propose(Value),
    Reply {
        label: &'static str,
        ok: bool,
    },
    Answer(bool),
}

fn a_move() -> impl Strategy<Value = Move> {
    let label = prop_oneof![prop::sample::select(&HARMLESS[..]), prop::sample::select(&MATTERS[..])];
    let task = (1..4u64, 1..4u64, prop::sample::select(vec!["working", "listening", "done"])).prop_map(
        |(epoch, rev, state)| json!({"event":"task","message":{"v":1,"epoch":epoch,"task":"t","rev":rev,"state":state}}),
    );
    let speech =
        prop::sample::select(vec!["started", "partial", "ended"]).prop_map(|s| json!({"event":"speech","state":s}));
    prop_oneof![
        6 => action().prop_map(Move::Event),
        14 => action().prop_map(Move::Propose),
        12 => (label, any::<bool>()).prop_map(|(label, ok)| Move::Reply { label, ok }),
        4 => any::<bool>().prop_map(Move::Answer),
        3 => checked().prop_map(Move::Event),
        4 => task.prop_map(Move::Event),
        3 => speech.prop_map(Move::Event),
        1 => Just(Move::Event(json!({"event":"stop"}))),
        1 => Just(Move::Event(json!({"event":"resume"}))),
        2 => Just(Move::Event(json!({"event":"typed","text":"more"}))),
        1 => any::<bool>().prop_map(|r| Move::Event(json!({"event":"ready","message":{"v":1,"resumed":r}}))),
        1 => Just(Move::Event(json!({"event":"user_input","source":"mouse"}))),
        3 => any::<bool>().prop_map(|up| Move::Event(json!({"event":"connection","up":up}))),
        3 => (0..6u64).prop_map(|f| Move::Event(json!({"event":"frame","frame":f,"display":1}))),
        4 => Just(Move::Event(json!({"event":"tick"}))),
        1 => id().prop_map(|id| Move::Event(json!({"event":"performed","id":id,"ok":true}))),
        1 => Just(Move::Event(json!({"event":"approval","approval":"ap1","digest":"x","yes":true}))),
    ]
}

/// The app's honest answer to the newest open request, or nothing.
fn to_event(a_move: Move, open: &Value, epoch: u64) -> Option<Value> {
    match (a_move, open["effect"].as_str()) {
        (Move::Propose(mut event), _) => {
            let good = json!({"epoch":epoch,"rev":3,"frame":0,"from_partial":false});
            event["message"] = merged(event["message"].clone(), &good);
            Some(event)
        }
        (Move::Event(event), _) => Some(event),
        (Move::Reply { label, .. }, Some("check_target")) => Some(json!({"event":"target_checked","id":open["id"],
            "check":open["check"],"found":true,"label":label,"role":"button","app":"Mail","secure":false})),
        (Move::Reply { ok, .. }, Some("perform")) => Some(json!({"event":"performed","id":open["id"],"ok":ok})),
        (Move::Answer(yes), Some("approval_show")) => {
            Some(json!({"event":"approval","approval":open["approval"],"digest":open["digest"],"yes":yes}))
        }
        _ => None,
    }
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 1500, failure_persistence: None, ..ProptestConfig::default() })]

    #[test]
    fn the_rules_hold_for_any_order_of_events(
        moves in prop::collection::vec((a_move(), prop_oneof![4 => 0..50u64, 1 => 0..3_000u64]), 1..120)
    ) {
        let (mut app, mut witness, mut open) = (App::new(), Witness::new(), Value::Null);
        // Most stories start with a person who asked and a server that understood.
        for start in [json!({"event":"typed","text":"please"}), json!({"event":"task","message":
            {"v":1,"epoch":1,"task":"t","rev":3,"state":"working"}})] {
            witness.before(&start, 0);
            app.at(0, start);
        }
        for (a_move, wait) in moves {
            let Some(event) = to_event(a_move, &open, witness.epoch) else { continue };
            let now = app.now + wait;
            witness.before(&event, now);
            let effects = app.at(now, event.clone());
            witness.after(&event, &effects, now)?;
            let asks = |e: &&Value| matches!(e["effect"].as_str(), Some("check_target" | "perform" | "approval_show"));
            if let Some(newest) = effects.iter().rfind(asks) {
                open = newest.clone();
            }
        }
        // The person lets go and the server says nothing more. The screen must not stay on.
        let mut last = vec![json!({"event":"speech","state":"ended"})];
        if open["effect"] == "approval_show" {
            last.push(json!({"event":"approval","approval":open["approval"],"digest":open["digest"],"yes":false}));
        }
        for event in last {
            let effects = app.send(event.clone());
            witness.before(&event, app.now);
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
    let good = json!({"v":1,"epoch":1,"task":"t","rev":1,"id":"a","frame":1,"display":1,"state":"working"});
    (name, prop::collection::hash_map(field(), odd_value(), 0..10), any::<bool>()).prop_map(
        move |(name, fields, mostly_good)| {
            let fields = Value::Object(fields.into_iter().collect());
            let message = if mostly_good { merged(good.clone(), &fields) } else { fields.clone() };
            merged(fields, &json!({"event": name, "message": message}))
        },
    )
}
