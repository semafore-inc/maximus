//! The state machine: one event in, a list of effects out.
//!
//! `events` applies an event, `advance` moves the queue on, and `report` tells the server and the bar. Events are
//! applied before anything moves, so a Stop, a correction or the person's own input always wins over work that became
//! due at the same moment.

mod advance;
mod events;
mod report;

use std::collections::{BTreeMap, BTreeSet, VecDeque};

use serde_json::Value;

use crate::action::Action;
use crate::approval::Approval;
use crate::effect::{self, BarState};
use crate::settings::Settings;

/// Waiting input actions. More than this means the server is not looking at what it does.
const MAX_WAITING: usize = 64;
/// Action names remembered for "at most once". When they are used up, new actions are refused.
const MAX_NAMES: usize = 200_000;
const MAX_DISPLAYS: usize = 64;
const MAX_PAST_TASKS: usize = 256;
const MAX_UNSENT: usize = 1_000;
const MAX_UNCERTAIN: usize = 64;
/// Two Escapes this close together mean Stop.
const ESCAPE_WINDOW_MS: u64 = 1_000;
/// How long the app may take to read a control.
const CHECK_LIMIT_MS: u64 = 5_000;
/// How long the app may take to report an action it was told to let go of.
const LET_GO_LIMIT_MS: u64 = 5_000;
/// How long the app may take to carry out an action, plus some time for every character typed.
const PERFORM_LIMIT_MS: u64 = 30_000;
const PERFORM_LIMIT_PER_CHAR_MS: u64 = 50;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum TaskState {
    Listening,
    Working,
    Finished,
}

#[derive(Clone, Debug)]
struct Task {
    name: String,
    rev: u64,
    /// The newest request it was reported for, and the one it began with.
    ask: u64,
    began: u64,
    state: TaskState,
    title: String,
}

#[derive(Clone, Debug)]
enum Stage {
    /// Not due yet, or its target is not read yet.
    Waiting { until: u64, for_silence: bool },
    /// The app is reading the target. The answer is thrown away when `void`, because the person moved something.
    Checking { until: u64, void: bool },
    /// The person is being asked.
    Asking { approval: Approval },
}

const READY: Stage = Stage::Waiting { until: 0, for_silence: false };

#[derive(Clone, Debug)]
struct Item {
    action: Action,
    arrived: u64,
    stage: Stage,
    /// The digest the person said yes to. It is used up by the next check, whatever that finds.
    approved: Option<String>,
    /// The person was asked about it. From then on it runs only with a yes.
    asked_about: bool,
}

#[derive(Clone, Debug)]
struct Running {
    action: Action,
    until: u64,
    /// The app was told to let go while this was under way.
    interrupted: bool,
    /// It belongs to a request that changed or closed, so how it ends says nothing about later steps.
    outdated: bool,
    /// Set for a consequential action, to warn before it is tried a second time.
    likeness: Option<String>,
}

/// The whole state. It lives for as long as the app runs. It has no `Debug`, so nothing in it can end up in a log.
pub struct Core {
    settings: Settings,
    now: u64,
    epoch: u64,
    told_epoch: Option<u64>,
    /// A request is open. Only the person can open one, and nothing the server proposes counts without it.
    asked: bool,
    online: bool,
    /// A connection came up at least once.
    linked: bool,
    task: Option<Task>,
    past_tasks: VecDeque<String>,
    reply: String,

    /// The newest picture of each display.
    frames: BTreeMap<u64, u64>,
    /// After a lost connection, the first new picture of each display. Older ones no longer count.
    looked_again: Option<BTreeMap<u64, u64>>,

    /// Every accepted action name, with how it ended.
    names: BTreeMap<[u8; 16], Option<Ending>>,
    name_limit: usize,
    queue: VecDeque<Item>,
    running: Option<Running>,
    approvals: u64,
    /// Counts the looks at a control. Only an answer with the newest number counts.
    checks: u64,
    /// Consequential actions that may or may not have happened.
    uncertain: VecDeque<String>,

    speaking: bool,
    /// Counts the times the person asked. The server repeats the newest one it has heard.
    ask: u64,
    /// The first `ask` of the open request. Anything older belongs to a request that closed.
    opened_ask: u64,
    /// The newest `ask`, if the server on this connection hears all of it. It then survives a server that forgot.
    fresh_ask: Option<u64>,
    /// The request was lost with the connection, and the person has to repeat it.
    ask_again: bool,
    /// The request closes then, unless the server answers it first.
    answer_due: Option<u64>,
    /// The numbers of the open request that the server did not ignore.
    wanted: BTreeSet<u64>,
    /// The task ended, as far as this number goes. It counts once nothing newer is wanted and the person is silent.
    finished_ask: Option<u64>,
    /// How long the server has said nothing while a request was open and nothing kept it waiting.
    silent_ms: u64,
    /// When the connection was lost, or when the person last asked for something since.
    offline_since: u64,
    last_input: Option<u64>,
    takeover_sent: bool,
    last_escape: Option<u64>,

    unsent: VecDeque<Value>,
    /// Actions that ended while the connection was down.
    ended_offline: VecDeque<String>,
    shown_bar: Option<(BarState, String)>,
    capturing: bool,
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
            asked: false,
            online: true,
            linked: false,
            task: None,
            past_tasks: VecDeque::new(),
            reply: String::new(),
            frames: BTreeMap::new(),
            looked_again: None,
            names: BTreeMap::new(),
            name_limit: MAX_NAMES,
            queue: VecDeque::new(),
            running: None,
            approvals: 0,
            checks: 0,
            uncertain: VecDeque::new(),
            speaking: false,
            ask: 0,
            opened_ask: 0,
            fresh_ask: None,
            ask_again: false,
            answer_due: None,
            wanted: BTreeSet::new(),
            finished_ask: None,
            silent_ms: 0,
            offline_since: 0,
            last_input: None,
            takeover_sent: false,
            last_escape: None,
            unsent: VecDeque::new(),
            ended_offline: VecDeque::new(),
            shown_bar: None,
            capturing: false,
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
        if self.silence_counts() {
            self.silent_ms = self.silent_ms.saturating_add(now.saturating_sub(self.now));
        }
        self.now = now;
        if self.apply(&event) {
            if self.told_epoch.is_none() {
                self.out.insert(0, effect::epoch(self.epoch));
                self.told_epoch = Some(self.epoch);
            }
            self.advance();
            self.refresh();
        }
        Value::Array(std::mem::take(&mut self.out)).to_string()
    }
}
