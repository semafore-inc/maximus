//! The state machine: one event in, a list of effects out.
//!
//! `events` applies an event, `asks` knows what the person still wants, `live` knows whether the screen is sent without a
//! request, `names` passes on what the controls in a picture are called, `wishes` what the person always wants, `advance`
//! moves the queue on, and `report` tells the server and the bar. Events are applied before anything moves, so a Stop, a
//! correction or the person's own input always wins over work that became due at the same moment.

mod advance;
mod asks;
mod ends;
mod events;
mod live;
mod names;
mod own_text;
mod report;
mod sent;
mod wishes;

use std::collections::{BTreeMap, VecDeque};

use serde_json::Value;

use self::asks::Asks;
use self::ends::Ends;
use self::live::Live;
use self::names::Names;
use self::report::Known;
use self::wishes::Wishes;
use crate::action::{Action, Spot};
use crate::approval::Approval;
use crate::effect::{self, BarState, Pictures, View};
use crate::observed::{Observed, Place};
use crate::settings::{self, Settings};

/// Waiting input actions. More than this means the server is not looking at what it does.
const MAX_WAITING: usize = 64;
/// Action names remembered for "at most once". When they are used up, new actions are refused.
const MAX_NAMES: usize = 200_000;
const MAX_DISPLAYS: usize = 64;
/// Pictures of which the core still knows the app in front. That is several minutes.
const MAX_PICTURED: usize = 2_000;
const MAX_PAST_TASKS: usize = 256;
const MAX_UNSENT: usize = 1_000;
const MAX_UNCERTAIN: usize = 64;
/// Steps the person said no to, remembered while they have not asked for something again.
const MAX_DENIED: usize = 64;
/// So many messages go out for one request without a question.
const MAX_SENT: usize = 5;
/// Two Escapes this close together mean Stop.
const ESCAPE_WINDOW_MS: u64 = 1_000;
/// How long the app may take to read a control.
const CHECK_LIMIT_MS: u64 = 5_000;
/// Time for the model to look at a spot that changed, and to mean it again.
const INSISTS_MS: u64 = 10_000;
/// After this many tries at the same spot in one request, the next one runs, whatever moves there.
const MOST_TURNED_BACK: usize = 2;
/// How many of them the core remembers.
const MAX_TURNED_BACK: usize = 50;
/// How long a question waits for the server to take up what the person wrote after it.
const ANEW_LIMIT_MS: u64 = 5_000;
/// How long the app may take to report an action it was told to let go of.
const LET_GO_LIMIT_MS: u64 = 5_000;
/// How long the app may take to carry out an action, plus some time for every character typed.
const PERFORM_LIMIT_MS: u64 = 30_000;
const PERFORM_LIMIT_PER_CHAR_MS: u64 = 50;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum TaskState {
    Working,
    Finished,
}

#[derive(Clone, Debug)]
struct Task {
    name: String,
    rev: u64,
    /// The request it was last reported for.
    ask: u64,
    state: TaskState,
    title: String,
}

/// Where the person's own pointer was when the app last told. No `Debug`, so that it cannot end up in a log.
#[derive(Clone)]
struct Pointer {
    at: u64,
    display: u64,
    x: Value,
    y: Value,
}

#[derive(Clone, Debug)]
enum Stage {
    /// Not due yet, or its target is not read yet.
    Waiting { until: u64, for_silence: bool },
    /// The app is reading the target. The answer is thrown away when `void`, because the person moved something.
    Checking { until: u64, void: bool },
    /// The person is being asked.
    Asking,
}

const READY: Stage = Stage::Waiting { until: 0, for_silence: false };

/// How long new voices can hold one step in all. A television or other people begin to speak again and again, and then it
/// would never run. A correction that begins up to 2.5 s after the first sound still has the 1.5 s that its words need to
/// reach the server, also in noise. In a room that is never quiet, every step can wait this long, so it is no longer.
const LONGEST_HOLD_MS: u64 = 4_000;

/// How long the server has, once the person has finished, to say what their words were, before a message that they asked for
/// earlier leads to a question. It hears the end of a sentence later than the app does, and then the model has to read it.
const NEWER_WORDS_MS: u64 = 1_500;
/// A message waits for that no longer than this after it came. Otherwise it would never go out beside a television.
const LONGEST_NEWER_WORDS_MS: u64 = 10_000;

#[derive(Clone, Debug)]
struct Item {
    action: Action,
    /// The newest request that the person had said to its end when this came, up to its own. What came after that, the server
    /// may not have known.
    heard: Option<u64>,
    arrived: u64,
    stage: Stage,
    /// The digest the person said yes to. It is used up by the next check, whatever that finds.
    approved: Option<String>,
    /// The app that was in front in the picture it is based on, if that is known.
    pictured: Option<String>,
    /// The last question about it. Once there is one, it runs only with a yes.
    asked: Option<Approval>,
    /// What on that card may be a message.
    texts: Vec<String>,
    /// It waits for news from the server, and goes on as soon as that comes.
    held: bool,
    /// Since when it waits only because of a new voice. It keeps that when it is read again.
    voice_since: Option<u64>,
    /// The step before it did not run because the spot had changed, and it means the same one. The model saw it again.
    insists: Option<TurnedBack>,
}

/// A step that did not run because its spot had changed, or because what has the keyboard takes no text.
#[derive(Clone, Debug)]
struct TurnedBack {
    /// The request it was for.
    task: String,
    rev: u64,
    /// Nothing for text.
    spot: Option<Spot>,
    /// What lay there, and where a drag would have ended.
    controls: (Place, Option<Place>),
    /// From then on the model has to see the spot once more.
    until: u64,
}

impl TurnedBack {
    fn new(action: &Action, seen: &Observed, now: u64) -> Self {
        let controls = (seen.at.clone(), seen.to.clone());
        let until = now.saturating_add(INSISTS_MS);
        Self { task: action.task.clone(), rev: action.rev, spot: action.spot(), controls, until }
    }

    fn is_near(&self, spot: Option<Spot>) -> bool {
        match (self.spot, spot) {
            (Some(before), Some(spot)) => spot.is_near(before),
            (before, spot) => before.is_none() && spot.is_none(),
        }
    }

    /// The same place in the same request, and the same kind of control in the same app. Its name may be a clock, and a page
    /// may have built it anew.
    fn is_like(&self, action: &Action, seen: &Observed) -> bool {
        let kind = |place: &Place| (place.role.clone(), place.app.clone(), place.bundle.clone());
        (self.task.as_str(), self.rev) == (action.task.as_str(), action.rev)
            && self.is_near(action.spot())
            && kind(&self.controls.0) == kind(&seen.at)
            && self.controls.1.as_ref().map(kind) == seen.to.as_ref().map(kind)
    }

    /// Nothing about the controls has changed.
    fn is_same(&self, seen: &Observed) -> bool {
        (&self.controls.0, &self.controls.1) == (&seen.at, &seen.to)
    }

    /// It has the same name, or is known to be the same one.
    fn is_named_like(&self, seen: &Observed) -> bool {
        let (before, now) = (&self.controls.0, &seen.at);
        (!now.label.is_empty() && before.label == now.label)
            || (before.element == now.element && now.element.as_ref().is_some_and(|element| !element.is_empty()))
    }
}

impl Item {
    /// The approval on the screen, if there is one.
    fn question(&self) -> Option<&Approval> {
        self.asked.as_ref().filter(|_| matches!(self.stage, Stage::Asking))
    }
}

#[derive(Clone, Debug)]
struct Running {
    action: Action,
    until: u64,
    /// The app was told to let go while this was under way.
    interrupted: bool,
    /// It belongs to a request that changed or closed, so how it ends says nothing about later steps.
    outdated: bool,
    /// Set for a consequential action: the app where typed text is no longer waiting once this is done.
    settles: Option<String>,
    /// Set for a consequential action, to warn before it is tried a second time.
    likeness: Option<String>,
    /// What it was really carried out on.
    known: Known,
}

/// The whole state. It lives for as long as the app runs. It has no `Debug`, so nothing in it can end up in a log.
pub struct Core {
    settings: Settings,
    now: u64,
    epoch: u64,
    told_epoch: Option<u64>,
    /// Only the person can ask for something, and nothing the server proposes counts without it.
    asks: Asks,
    online: bool,
    /// A connection came up at least once.
    linked: bool,
    task: Option<Task>,
    past_tasks: VecDeque<String>,
    /// What the server said it is listening to: the request and a title.
    heard: Option<(u64, String)>,
    pointer: Option<Pointer>,
    reply: String,

    /// The newest picture of each display.
    frames: BTreeMap<u64, u64>,
    /// The app in front in each of the last pictures, by picture and display.
    pictured: BTreeMap<(u64, u64), String>,
    /// The app that a step opened last, and the newest picture at that time. Later steps may have been planned with it.
    opened: Option<(String, u64)>,
    /// After a lost connection, the first new picture of each display. Older ones no longer count.
    looked_again: Option<BTreeMap<u64, u64>>,

    /// Every accepted action name, with how it ended, and whether what it did was serious.
    names: BTreeMap<[u8; 16], Option<(Ending, Option<bool>)>>,
    /// The last step did not run because its spot had changed. A film would never hold still, so the next one may.
    turned_back: Option<TurnedBack>,
    /// All that were turned back like that lately, so that nothing is turned back for ever.
    all_turned_back: VecDeque<TurnedBack>,
    name_limit: usize,
    queue: VecDeque<Item>,
    running: Option<Running>,
    approvals: u64,
    /// Counts the looks at a control. Only an answer with the newest number counts.
    checks: u64,
    /// Consequential actions that may or may not have happened.
    uncertain: VecDeque<String>,
    /// What the approvals showed that got a no, and the newest request at that time. The same is not asked about again.
    denied: VecDeque<(u64, String)>,
    /// Which speech broke off. No message goes out without a question for that request or an earlier one.
    ends: Ends,

    /// The request was lost with the connection, and the person has to repeat it.
    ask_again: bool,
    /// All words that the person typed for the open requests, each with its request.
    typed: Vec<(u64, String)>,
    /// They also spoke, or gave the computer back before they typed, so there are words that the core does not know.
    has_unheard: bool,
    /// The messages that went out, or that the person said no to.
    sent: sent::Sent,
    /// What Maximus typed and may not have sent yet.
    own_text: own_text::OwnText,
    /// The app does all that a message needs to go out without a question.
    protects_messages: bool,
    /// How long the server has said nothing while it should have.
    silent_ms: u64,
    /// It was silent for too long, and has not answered anything newer since.
    unreachable: bool,
    live: Live,
    names_of_controls: Names,
    wishes: Wishes,
    last_input: Option<u64>,
    takeover_sent: bool,
    last_escape: Option<u64>,

    unsent: VecDeque<Value>,
    /// Until then, no question comes up, because the person wrote something that the server has not taken up.
    anew: Option<u64>,
    /// Actions that ended while the connection was down.
    ended_offline: VecDeque<String>,
    shown_bar: Option<(BarState, String)>,
    shown_pictures: Pictures,
    /// What the server on this connection was told about the pictures.
    told_view: Option<Option<View>>,
    wake_at: Option<u64>,
    out: Vec<Value>,
}

/// How an action ended, in the contract's words.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Ending {
    Done,
    Denied,
    Refused,
    Stale,
    Cancelled,
    Failed,
    Unknown,
}

impl Core {
    /// A new core. Settings that cannot be read leave the defaults in place.
    #[must_use]
    pub fn new(settings_json: &str) -> Self {
        let given = serde_json::from_str(settings_json).unwrap_or(Value::Null);
        Self {
            settings: Settings::default().changed_by(&given),
            now: 0,
            epoch: 1,
            told_epoch: None,
            asks: Asks::default(),
            online: true,
            linked: false,
            task: None,
            past_tasks: VecDeque::new(),
            heard: None,
            pointer: None,
            reply: String::new(),
            frames: BTreeMap::new(),
            pictured: BTreeMap::new(),
            opened: None,
            looked_again: None,
            names: BTreeMap::new(),
            turned_back: None,
            all_turned_back: VecDeque::new(),
            name_limit: MAX_NAMES,
            queue: VecDeque::new(),
            running: None,
            approvals: 0,
            checks: 0,
            uncertain: VecDeque::new(),
            denied: VecDeque::new(),
            ends: Ends::default(),
            ask_again: false,
            typed: Vec::new(),
            has_unheard: true,
            sent: sent::Sent::default(),
            own_text: own_text::OwnText::default(),
            protects_messages: settings::protects_messages(&given),
            silent_ms: 0,
            unreachable: false,
            live: Live::default(),
            names_of_controls: Names::default(),
            wishes: Wishes::new(&given),
            last_input: None,
            takeover_sent: false,
            last_escape: None,
            unsent: VecDeque::new(),
            anew: None,
            ended_offline: VecDeque::new(),
            shown_bar: None,
            shown_pictures: Pictures::default(),
            told_view: None,
            wake_at: None,
            out: Vec::new(),
        }
    }

    /// The same core with a smaller memory for action names, so that a test can fill it.
    #[must_use]
    pub fn with_name_limit(mut self, limit: usize) -> Self {
        self.name_limit = limit.min(MAX_NAMES);
        self
    }

    /// Applies one event and returns the effects as a JSON array. An event that cannot be read changes nothing.
    pub fn handle(&mut self, event_json: &str, now_ms: u64) -> String {
        let Ok(event) = serde_json::from_str::<Value>(event_json) else {
            return "[]".to_owned();
        };
        // A clock that jumps back must not make a wait look finished or an old Escape look new.
        let now = self.now.max(now_ms);
        // Until this event, everything was as the last one left it.
        let passed = now.saturating_sub(self.now);
        if self.silence_counts() {
            self.silent_ms = self.silent_ms.saturating_add(passed);
        }
        self.count_behind(passed);
        self.now = now;
        if self.apply(&event) {
            if self.told_epoch.is_none() {
                self.out.insert(0, effect::epoch(self.epoch));
                self.told_epoch = Some(self.epoch);
            }
            self.advance();
            if !self.asks.is_open() {
                self.denied.clear();
            }
            self.note_silence();
            self.send_changed_wishes();
            self.refresh();
        }
        Value::Array(std::mem::take(&mut self.out)).to_string()
    }
}
