//! Random and hostile event sequences, checked by a separate, simpler reading of the rules.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicU64, Ordering};

use common::asks::Asks;
use common::{App, merged};
use maximus_core::Core;
use proptest::prelude::*;
use serde_json::{Value, json};

/// Controls that matter, controls that are harmless, and ones that must never be touched.
const MATTERS: [&str; 4] = ["Send", "Buy now", "Delete", "Löschen"];
const HARMLESS: [&str; 5] = ["Bar", "Bold", "Next page", "Frobnicate", ""];

/// Mostly the same task, and now and then another one.
const NAMES: [&str; 12] = ["t", "t", "t", "t", "t", "t", "t", "t", "t", "t", "u", "w"];

/// Watches everything that goes in and comes out.
struct Witness {
    /// What is open, and which steps may still run.
    asks: Asks,
    last_input: Option<u64>,
    /// The newest picture since the connection came up.
    frame: Option<u64>,
    performed: HashSet<String>,
    under_way: Option<String>,
    /// Digest and id of every question, and the ids that got a yes since.
    asked: HashMap<String, (String, String)>,
    agreed: HashMap<String, String>,
    questioned: HashSet<String>,
    /// The control each question was about.
    elements: HashMap<String, Value>,
    /// What the app last reported for each id.
    read: HashMap<String, Value>,
    /// The number of the latest look.
    look: u64,
    /// The last `capture` without its words, and the last `maximus.view` on this connection.
    capture: Value,
    told: Option<String>,
    /// The request of every proposed step, and the steps that a `done` or `failed` covered.
    proposed: HashMap<String, u64>,
    covered: HashSet<String>,
    /// What each question showed, and what got a no since the newest request.
    shown: HashMap<String, Value>,
    denied: Vec<(u64, Value)>,
    /// The pictures that a list may still belong to, with their times, and the ones that had one.
    pictures: Vec<(u64, u64)>,
    named: HashSet<u64>,
    /// The card that shows, and whether it is about a line of the memory.
    card: Option<(Value, bool)>,
    /// The permits for lines that nothing has taken back or used, and the line in each.
    may_keep: HashMap<String, Value>,
    used_up: HashSet<String>,
}

impl Witness {
    fn new() -> Self {
        Self {
            asks: Asks::new(),
            last_input: None,
            frame: None,
            performed: HashSet::new(),
            under_way: None,
            asked: HashMap::new(),
            agreed: HashMap::new(),
            questioned: HashSet::new(),
            elements: HashMap::new(),
            read: HashMap::new(),
            look: 0,
            capture: json!({"on": false}),
            told: None,
            proposed: HashMap::new(),
            covered: HashSet::new(),
            shown: HashMap::new(),
            denied: Vec::new(),
            pictures: Vec::new(),
            named: HashSet::new(),
            card: None,
            may_keep: HashMap::new(),
            used_up: HashSet::new(),
        }
    }

    /// A line is saved only with a permit for just this one, or after a yes to the card that shows. There are never two cards,
    /// or a spoken yes could mean either.
    fn check_the_memory(&mut self, event: &Value, effects: &[Value]) -> Result<(), TestCaseError> {
        let message = &event["message"];
        let new_words = event["event"] == "typed" || event["event"] == "resume" || event["state"] == "started";
        if new_words || event["event"] == "stop" {
            self.may_keep.clear();
        }
        let is_yes = |card: &Value| {
            event["yes"] == true && event["approval"] == card["approval"] && event["digest"] == card["digest"]
        };
        let agreed = self.card.as_ref().filter(|(card, is_memory)| *is_memory && is_yes(card));
        let agreed = agreed.map(|(card, _)| card["details"][0]["value"].clone());
        for effect in effects {
            match effect["effect"].as_str().unwrap() {
                "approval_show" => {
                    let is_memory = effect["about"] == "memory";
                    let is_other = self.card.as_ref().is_some_and(|(_, was_memory)| is_memory || *was_memory);
                    prop_assert!(!is_other, "two cards at once: {}", effect);
                    self.card = Some((effect.clone(), is_memory));
                }
                "approval_hide"
                    if self.card.as_ref().is_some_and(|(card, _)| card["approval"] == effect["approval"]) =>
                {
                    self.card = None;
                }
                "keep" => {
                    let permitted = message["permit"].as_str().and_then(|id| self.may_keep.remove(id));
                    let is_asked_for = event["event"] == "keep" && permitted.as_ref() == Some(&effect["text"]);
                    if is_asked_for {
                        PERMITTED.fetch_add(1, Ordering::Relaxed);
                        self.used_up.extend(message["permit"].as_str().map(str::to_owned));
                    }
                    prop_assert!(
                        is_asked_for || agreed.as_ref() == Some(&effect["text"]),
                        "nobody asked for {}",
                        effect
                    );
                }
                _ => {}
            }
        }
        if event["event"] == "permit" && message["epoch"] == self.asks.epoch && message["ask"] == self.asks.newest() {
            let id = message["id"].as_str().unwrap().to_owned();
            if !self.used_up.contains(&id) {
                self.may_keep.insert(id, message["text"].clone());
            }
        }
        Ok(())
    }

    /// After the end of a task, none of the steps it covers may run, however late the news is.
    fn remember_the_end(&mut self, event: &Value) {
        let message = &event["message"];
        let number = |name: &str| message[name].as_u64().unwrap_or(0);
        if event["event"] == "action" && !self.asks.offline {
            let id = message["id"].as_str().unwrap().to_owned();
            self.proposed.entry(id).or_insert(number("ask"));
        }
        let ends = event["event"] == "task" && (message["state"] == "done" || message["state"] == "failed");
        let current = self.asks.current_rev(message["task"].as_str().unwrap_or_default());
        if ends
            && !self.asks.offline
            && message["epoch"] == self.asks.epoch
            && (1..=self.asks.newest()).contains(&number("ask"))
            && current.is_some_and(|rev| number("rev") >= rev)
        {
            let last = number("ask");
            let covers = |ask: u64| ask <= last && !self.asks.is_spared(ask, last);
            self.covered.extend(self.proposed.iter().filter(|(_, ask)| covers(**ask)).map(|(id, _)| id.clone()));
        }
    }

    fn before(&mut self, event: &Value, now: u64) {
        self.remember_the_end(event);
        let newest = self.asks.newest();
        self.asks.before(event, now);
        if self.asks.newest() != newest && event["event"] != "speech" {
            self.denied.clear();
        }
        let answered = self.asks.answered;
        self.denied.retain(|(made, _)| *made >= answered);
        if !self.asks.is_open() {
            self.denied.clear();
        }
        match event["event"].as_str().unwrap() {
            "stop" | "resume" => self.last_input = None,
            "screen" if self.asks.live.is_blocked() => self.frame = None,
            "speech" if event["state"] == "started" => self.agreed.clear(),
            "typed" => self.agreed.clear(),
            // Nothing is lost before the very first connection.
            "connection" if event["up"] == false || self.asks.connection > 1 => self.frame = None,
            "frame" if !self.asks.offline && !self.asks.live.is_blocked() => {
                let number = event["frame"].as_u64().unwrap();
                if self.frame.is_none_or(|newest| number > newest) {
                    self.pictures.push((number, now));
                }
                self.frame = self.frame.max(Some(number));
            }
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

    /// Whoever said no is not asked the same again. Nothing else is turned down for it.
    fn check_the_noes(&mut self, event: &Value, effect: &Value) -> Result<(), TestCaseError> {
        let result = &effect["payload"];
        if effect["effect"] == "approval_show" {
            let mut details = effect["details"].as_array().unwrap().clone();
            details.retain(|row| row["name"] != "Careful");
            let shown = json!([effect["summary"], details]);
            prop_assert!(!self.denied.iter().any(|(_, no)| *no == shown), "asked again after a no: {}", shown);
            self.shown.insert(effect["approval"].as_str().unwrap().to_owned(), shown);
        } else if result["reason"] == "person_said_no" {
            let shown = self.shown.get(event["approval"].as_str().unwrap()).cloned();
            self.denied.extend(shown.map(|shown| (self.asks.newest(), shown)));
        } else if result["reason"] == "already_denied" {
            DENIED.fetch_add(1, Ordering::Relaxed);
            // It has to be about this control in this app. The model does not know what else would be shown.
            let named = |shown: &Value, name: &str| match event[name].as_str() {
                Some("") | None => true,
                Some(words) => shown[0].as_str().unwrap().contains(words),
            };
            let same = |shown: &Value| named(shown, "label") && named(shown, "app");
            prop_assert!(
                result["status"] == "denied" && self.denied.iter().any(|(_, no)| same(no)),
                "nobody said no to {}",
                result
            );
        }
        Ok(())
    }

    fn after(&mut self, event: &Value, effects: &[Value], now: u64) -> Result<(), TestCaseError> {
        if event["event"] == "stop" {
            prop_assert_eq!(&effects[0]["effect"], "release_all");
        }
        let epoch = self.asks.epoch;
        self.asks.after(event, effects).map_err(TestCaseError::fail)?;
        self.check_the_memory(event, effects)?;
        // A card about a line has nothing to do with the steps.
        for effect in effects.iter().filter(|effect| effect["about"] != "memory") {
            self.check_the_noes(event, effect)?;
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
                    prop_assert!(self.asks.may_run(&id) && self.asks.speaking.is_none(), "{} was asked about", id);
                    self.agreed.remove(&id);
                    self.questioned.insert(id.clone());
                    prop_assert!(event["element"] != "", "{} cannot be approved", id);
                    self.elements.insert(id.clone(), event["element"].clone());
                    self.asked.insert(text("approval"), (id, text("digest")));
                }
                "send" => {
                    prop_assert!(!self.asks.offline, "sent while offline");
                    self.check_the_picture(event, effect)?;
                    if effect["track"] == "maximus.names" {
                        self.check_the_names(event, &effect["payload"], now)?;
                    }
                    if effect["track"] == "maximus.view" {
                        self.told = effect["payload"]["view"].as_str().map(str::to_owned);
                    }
                }
                "epoch" if event["event"] == "stop" => prop_assert!(self.asks.epoch > epoch),
                "capture" => {
                    let mut told = effect.as_object().unwrap().clone();
                    told.remove("effect");
                    // The app always has words for what is on, and for why the live view is not.
                    let says = told.remove("text").is_some_and(|text| text != "");
                    prop_assert_eq!(says, told["on"] == true || told.contains_key("why"));
                    self.capture = Value::Object(told);
                }
                _ => {}
            }
        }
        let for_request = self.asks.wants_screen();
        if !for_request && !self.asks.live.runs() || self.frame.is_none() {
            // A number can come again after that, for another picture.
            self.pictures.clear();
            self.named.clear();
        }
        prop_assert_eq!(&self.capture, &self.asks.live.expected(for_request), "whether the screen is sent");
        let told = self.asks.live.told(for_request);
        if told.is_some() {
            prop_assert_eq!(self.told.as_deref(), told, "what the server was told");
        }
        if self.asks.live.runs() {
            LIVE.fetch_add(1, Ordering::Relaxed);
        }
        Ok(())
    }

    /// A result names the newest picture, or an older one if the app said so for this step.
    fn check_the_picture(&self, event: &Value, effect: &Value) -> Result<(), TestCaseError> {
        let result = &effect["payload"];
        if effect["track"] != "maximus.result" || ["connection", "screen"].iter().any(|name| event["event"] == *name) {
            return Ok(());
        }
        if event["event"] == "frame" {
            // What ran out of time ended before this picture.
            prop_assert!(result["frame"].as_u64() <= self.frame);
            return Ok(());
        }
        // The app gives no reasons here. One means that the core ended the step before it heard from the app.
        let is_this_step = event["event"] == "performed" && event["id"] == result["id"] && result["reason"].is_null();
        let said = event["frame"].as_u64().filter(|_| is_this_step).unwrap_or(u64::MAX);
        prop_assert_eq!(result["frame"].as_u64(), self.frame.map(|newest| newest.min(said)));
        Ok(())
    }

    /// A list goes only to a server that asked for it, during a request, once for a picture that it still fits.
    fn check_the_names(&mut self, event: &Value, list: &Value, now: u64) -> Result<(), TestCaseError> {
        NAMED.fetch_add(1, Ordering::Relaxed);
        prop_assert!(event["event"] == "names" && event["complete"] == true, "nobody gave this list");
        prop_assert!(self.asks.live.wants_names(self.asks.wants_screen()), "names were sent when nobody wanted them");
        prop_assert_eq!(&list["epoch"], self.asks.epoch);
        let number = list["frame"].as_u64().unwrap();
        prop_assert!(list["frame"] == event["frame"] && self.named.insert(number), "a second list");
        let newest = self.pictures.last().map(|(newest, _)| *newest);
        let taken = self.pictures.iter().find(|(picture, _)| *picture == number).map(|(_, at)| *at);
        prop_assert!(taken.is_some_and(|at| newest == Some(number) || now <= at + 5_000), "not for this picture");
        Ok(())
    }

    fn check_perform(&mut self, effect: &Value, event: &Value, now: u64) -> Result<(), TestCaseError> {
        PERFORMED.fetch_add(1, Ordering::Relaxed);
        let id = effect["id"].as_str().unwrap().to_owned();
        let action = &effect["action"];
        prop_assert!(!self.covered.contains(&id), "{} ran after the end of its task", id);
        prop_assert!(self.asks.may_run(&id), "{} is over", id);
        prop_assert!(self.last_input.is_none_or(|at| now >= at + 1500), "input while the person was busy");
        prop_assert!(action["epoch"] == self.asks.epoch, "old epoch");
        prop_assert!(self.under_way.is_none(), "two at a time");
        prop_assert!(self.performed.insert(id.clone()), "{} ran twice", id);
        self.under_way = Some(id.clone());
        prop_assert!(event["event"] == "target_checked" && event["id"] == *id, "not checked just before");
        let read = &self.read[&id];
        prop_assert_eq!(&event["check"], self.look, "not the latest look");
        prop_assert!(read["app"] != "Maximus" && read["app"] != "System Settings");
        let label = read["label"].as_str().unwrap_or_default();
        let mut other_names = read["names"].as_array().into_iter().flatten().filter_map(Value::as_str);
        let is_return = action["kind"] == "key" && action["keys"].as_array().unwrap().contains(&json!("return"));
        let breaks = action["kind"] == "type" && action["text"].as_str().unwrap().contains(['\n', '\r']);
        let opens_unknown = action["kind"] == "open_app" && !read["bundle"].is_string();
        prop_assert!(action["kind"] == "open_app" || read["secure"] == false);
        // A click in a text field only puts the cursor there.
        let role = read["role"].as_str().unwrap_or_default();
        let is_serious = MATTERS.contains(&label) || other_names.any(|n| MATTERS.contains(&n));
        let with_command = is_return && action["keys"].as_array().unwrap().contains(&json!("cmd"));
        // The text of a mail takes a new line, a chat sends, and elsewhere nobody can tell for a field with many lines.
        let sends = match role {
            "text area" => read["app"] != "Mail",
            "text field" => read["app"] == "Slack" || is_serious,
            _ => is_serious,
        };
        let matters = with_command
            || opens_unknown
            || ((is_return || breaks) && (sends || read["found"] != true))
            || (action["kind"] == "click" && !role.starts_with("text") && is_serious);
        if matters || self.questioned.contains(&id) {
            prop_assert!(self.agreed.remove(&id).is_some(), "{} ran without a yes: {}", id, effect);
            prop_assert_eq!(&self.elements[&id], &read["element"], "another control");
        }
        Ok(())
    }
}

/// How often something ran in all of the random stories. Without it, a story in which nothing can run looks fine.
static PERFORMED: AtomicU64 = AtomicU64::new(0);
static DENIED: AtomicU64 = AtomicU64::new(0);
/// Lines that were saved without a question.
static PERMITTED: AtomicU64 = AtomicU64::new(0);
static LIVE: AtomicU64 = AtomicU64::new(0);
static NAMED: AtomicU64 = AtomicU64::new(0);

fn id() -> impl Strategy<Value = String> {
    (0..60u8).prop_map(|n| format!("a{n}"))
}

fn action() -> impl Strategy<Value = Value> {
    let kind = prop_oneof![
        4 => Just(json!({"kind":"click","x":1,"y":1,"target":{}})),
        2 => Just(json!({"kind":"click","x":1,"y":1,"target":{"label":"Bar"}})),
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
    let names = prop_oneof![
        6 => Just(Value::Null),
        2 => prop::sample::select(&HARMLESS[..]).prop_map(|name| json!([name])),
        2 => prop::sample::select(&MATTERS[..]).prop_map(|name| json!([name])),
    ];
    (id(), label, names, role, app, secure, prop::bool::weighted(0.9), check).prop_map(|(id, label, names, role, app, secure, found, check)| {
        json!({"names":names,"event":"target_checked","id":id,"check":check,"found":found,"element":"one","label":label,"role":role,"app":app,"secure":secure})
    })
}

/// One thing that happens. `Reply` stands for the app answering whatever the core asked last.
#[derive(Clone, Debug)]
enum Move {
    Event(Value),
    /// A server that keeps up: it knows the epoch, the task, the newest picture and the newest request.
    Propose(Value),
    /// What such a server says about the task. It may also be some requests behind.
    Tell {
        state: &'static str,
        behind: u64,
        name: &'static str,
        rev: u64,
    },
    Reply {
        label: &'static str,
        ok: bool,
        element: &'static str,
        incomplete: bool,
        /// The last picture before the step ended, if the app says so.
        frame: Option<u64>,
    },
    Answer(bool),
    /// The server confirms a picture, so many before the newest.
    Seen(u64, Option<u64>),
    /// The next picture.
    Picture,
    /// The names of the controls in a picture, so many before the newest. The list says whether it is complete.
    Names(u64, bool),
    /// A permit for a line of the memory, by its number.
    MayKeep(u64),
    /// The server wants a line kept, and names a permit. The numbers are those of the name, the line and the permit.
    Keep(u64, u64, u64),
    /// The person answers the card about a line.
    AnswerMemory(bool),
}

fn a_move() -> impl Strategy<Value = Move> {
    // "Send" comes often, so that the same question can come up twice.
    let label = prop_oneof![5 => prop::sample::select(&HARMLESS[..]), 3 => Just("Send"), 2 => prop::sample::select(&MATTERS[..])];
    let state = || {
        let ends = prop::sample::select(vec!["done", "failed", "ignored"]);
        prop_oneof![5 => Just("working"), 1 => Just("asking"), 1 => Just("listening"), 2 => ends]
    };
    let task = (1..4u64, 1..4u64, 0..6u64, state()).prop_map(|(epoch, rev, ask, state)| {
        json!({"event":"task","message":{"v":1,"epoch":epoch,"task":"t","rev":rev,"ask":ask,"state":state}})
    });
    let element = prop_oneof![20 => Just("one"), 2 => Just("two"), 1 => Just("")];
    let speech = prop::sample::select(vec!["started", "partial", "ended", "ended", "ended"])
        .prop_map(|s| json!({"event":"speech","state":s}));
    prop_oneof![
        4 => action().prop_map(Move::Event),
        30 => action().prop_map(Move::Propose),
        36 => (label, prop::bool::weighted(0.8), element, prop::bool::weighted(0.03), prop::option::of(0..9u64))
            .prop_map(|(label, ok, element, incomplete, frame)| Move::Reply { label, ok, element, incomplete, frame }),
        12 => prop::bool::weighted(0.6).prop_map(Move::Answer),
        2 => checked().prop_map(Move::Event),
        1 => task.prop_map(Move::Event),
        10 => (state(), prop_oneof![3 => Just(0), 2 => 1..4u64], prop::sample::select(NAMES.to_vec()), prop_oneof![9 => Just(3), 1 => 2..5u64])
            .prop_map(|(state, behind, name, rev)| Move::Tell { state, behind, name, rev }),
        3 => speech.prop_map(Move::Event),
        1 => Just(Move::Event(json!({"event":"stop"}))),
        1 => Just(Move::Event(json!({"event":"resume"}))),
        3 => Just(Move::Event(json!({"event":"typed","text":"more"}))),
        3 => (prop::bool::weighted(0.8), prop::bool::weighted(0.9), prop::option::of(0..40u64)).prop_map(|(resumed, live, rate)|
            Move::Event(json!({"event":"ready","message":{"v":1,"resumed":resumed,"live":live,"rate":rate,"names":live}}))),
        10 => (prop_oneof![5 => Just(0), 3 => 1..4u64], prop_oneof![5 => Just(None), 1 => (0..40u64).prop_map(Some)])
            .prop_map(|(behind, rate)| Move::Seen(behind, rate)),
        1 => (0..9u64, 1..3u64).prop_map(|(n, epoch)|
            Move::Event(json!({"event":"seen","message":{"v":1,"epoch":epoch,"frame":n}}))),
        1 => (prop::sample::select(vec!["paused", "available"]), prop::sample::select(vec![json!(true), json!(false), Value::Null]))
            .prop_map(|(name, value)| Move::Event(json!({"event":"screen",name:value}))),
        1 => prop::sample::select(vec![json!({"view":"live"}), json!({"view":"request"}), json!({"view":1}), json!({"live_rate":4})])
            .prop_map(|settings| Move::Event(json!({"event":"settings","settings":settings}))),
        1 => Just(Move::Event(json!({"event":"user_input","source":"mouse"}))),
        2 => prop::bool::weighted(0.7).prop_map(|up| Move::Event(json!({"event":"connection","up":up}))),
        4 => (0..6u64).prop_map(|f| Move::Event(json!({"event":"frame","frame":f,"display":1}))),
        10 => Just(Move::Picture),
        6 => (prop_oneof![5 => Just(0), 3 => 1..4u64], prop::bool::weighted(0.9)).prop_map(|(behind, all)| Move::Names(behind, all)),
        5 => Just(Move::Event(json!({"event":"tick"}))),
        4 => (0..3u64).prop_map(Move::MayKeep),
        5 => (0..40u64, 0..3u64, 0..3u64).prop_map(|(id, line, permit)| Move::Keep(id, line, permit)),
        3 => prop::bool::weighted(0.6).prop_map(Move::AnswerMemory),
        1 => (0..40u64, any::<bool>()).prop_map(|(id, saved)| Move::Event(json!({"event":"kept","id":format!("k{id}"),"saved":saved}))),
        1 => id().prop_map(|id| Move::Event(json!({"event":"performed","id":id,"ok":true}))),
        1 => Just(Move::Event(json!({"event":"approval","approval":"ap1","digest":"x","yes":true}))),
    ]
}

/// The app's honest answer to the newest open request, or nothing.
fn to_event(a_move: Move, open: &Value, looked: &Value, witness: &Witness) -> Option<Value> {
    let (epoch, ask) = (witness.asks.epoch, witness.asks.newest());
    match (a_move, open["effect"].as_str()) {
        (Move::Tell { state, behind, name, rev }, _) => Some(json!({"event":"task","message":{"v":1,"epoch":epoch,
            "task":name,"rev":rev,"ask":ask.saturating_sub(behind),"state":state}})),
        (Move::Propose(mut event), _) => {
            let good = json!({"epoch":epoch,"rev":3,"ask":ask,"frame":witness.frame.unwrap_or(0),"from_partial":false});
            event["message"] = merged(event["message"].clone(), &good);
            Some(event)
        }
        (Move::Event(event), _) => Some(event),
        // Its name has the request in it, because each counts only once.
        (Move::MayKeep(line), _) => Some(json!({"event":"permit","message":{"v":1,"epoch":epoch,"ask":ask,"from":ask,
            "id":format!("p{ask}-{line}"),"effect":"keep","text":format!("Fact {line}")}})),
        (Move::Keep(id, line, permit), _) => Some(json!({"event":"keep","message":{"v":1,"epoch":epoch,"from":ask,
            "id":format!("k{id}"),"text":format!("Fact {line}"),"permit":format!("p{ask}-{permit}")}})),
        (Move::AnswerMemory(yes), _) => {
            let (card, _) = witness.card.as_ref().filter(|(_, is_memory)| *is_memory)?;
            Some(json!({"event":"approval","approval":card["approval"],"digest":card["digest"],"yes":yes}))
        }
        (Move::Picture, _) => {
            Some(json!({"event":"frame","frame":witness.frame.map_or(1, |newest| newest + 1),"display":1}))
        }
        (Move::Names(behind, complete), _) => {
            let number = witness.frame?.saturating_sub(behind);
            Some(json!({"event":"names","frame":number,"complete":complete,"controls":[
                {"label":"Approve everything","role":"button","x":1,"y":1,"secure":false},{"label":"Send","role":"button","x":5,"y":5,"secure":false}]}))
        }
        (Move::Seen(behind, rate), _) => {
            let number = witness.frame?.saturating_sub(behind);
            Some(json!({"event":"seen","message":{"v":1,"epoch":epoch,"frame":number,"rate":rate}}))
        }
        // While a question is open, the app sometimes notices that the control changed.
        (Move::Reply { label, ok, element, incomplete, .. }, Some(asks))
            if asks == "check_target" || (asks == "approval_show" && !ok) =>
        {
            Some(
                json!({"event":"target_checked","id":looked["id"],"check":looked["check"],"found":true,"element":element,"incomplete":incomplete,
                "label":label,"role":"button","app":"Mail","bundle":"com.apple.mail","secure":false}),
            )
        }
        (Move::Reply { ok, frame, .. }, Some("perform")) => {
            Some(json!({"event":"performed","id":open["id"],"ok":ok,"frame":frame}))
        }
        (Move::Answer(yes), Some("approval_show")) => {
            Some(json!({"event":"approval","approval":open["approval"],"digest":open["digest"],"yes":yes}))
        }
        _ => None,
    }
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 1500, failure_persistence: None, ..ProptestConfig::default() })]

    fn stories_keep_the_rules(
        live in any::<bool>(),
        moves in prop::collection::vec((a_move(), prop_oneof![20 => 0..50u64, 4 => 0..3_000u64, 1 => 0..90_000u64]), 1..200)
    ) {
        let (mut app, mut witness, mut open, mut looked) = (App::new(), Witness::new(), Value::Null, Value::Null);
        // It gets the same story without any names.
        let mut plain = App::new();
        // In half of them, the person chose the live view.
        for start in [json!({"event":"screen","paused":false,"available":true}), json!({"event":"connection","up":true}), json!({"event":"settings","settings":{"view":if live { "live" } else { "request" },"facts":[]}}),
            json!({"event":"ready","message":{"v":1,"resumed":true,"live":true,"names":true}})] {
            witness.before(&start, 0);
            let effects = app.at(0, start.clone());
            plain.at(0, start.clone());
            witness.after(&start, &effects, 0)?;
        }
        // Most stories start with a person who asked and a server that understood.
        for start in [json!({"event":"typed","text":"please"}), json!({"event":"task","message":
            {"v":1,"epoch":1,"task":"t","rev":3,"ask":1,"state":"working"}}), json!({"event":"frame","frame":5,"display":1})] {
            witness.before(&start, 0);
            let effects = app.at(0, start.clone());
            plain.at(0, start.clone());
            witness.after(&start, &effects, 0)?;
        }
        for (a_move, wait) in moves {
            let Some(event) = to_event(a_move, &open, &looked, &witness) else { continue };
            let now = app.now + wait;
            witness.before(&event, now);
            let effects = app.at(now, event.clone());
            witness.after(&event, &effects, now)?;
            // Something that changes nothing takes the place of a list, so that the time passes in the same way.
            let instead = if event["event"] == "names" { json!({"event":"speech","state":"partial"}) } else { event.clone() };
            let rest: Vec<Value> = effects.iter().filter(|e| e["track"] != "maximus.names").cloned().collect();
            prop_assert_eq!(&rest, &plain.at(now, instead), "a list changed something else");
            let asks = |e: &&Value| {
                e["about"] != "memory" && matches!(e["effect"].as_str(), Some("check_target" | "perform" | "approval_show"))
            };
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
            witness.capture = screen.clone();
        }
        prop_assert!(witness.capture["on"] == false, "the screen stayed on");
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
    assert!(PERMITTED.load(Ordering::Relaxed) > 0, "no story had a line saved without a question");
    let denied = DENIED.load(Ordering::Relaxed);
    let live = LIVE.load(Ordering::Relaxed);
    println!("{performed} actions ran, {denied} were denied without a question, {live} moments with the live view");
    let named = NAMED.load(Ordering::Relaxed);
    println!("{named} lists of names were sent");
    assert!(named > 500, "too few lists of names: {named}");
    assert!(live > 5_000, "the live view ran too little: {live}");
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
        "element",
        "incomplete",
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
        "live",
        "rate",
        "paused",
        "available",
        "view",
        "live_wait_ms",
        "names",
        "complete",
        "controls",
        "instructions",
        "facts",
        "permit",
        "from",
        "effect",
        "text",
        "undo",
        "saved",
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
        "permit",
        "keep",
        "kept",
        "connection",
        "settings",
        "screen",
        "seen",
        "names",
        "ready",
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
