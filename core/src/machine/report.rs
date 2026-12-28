//! What the server and the person are told.

use serde_json::{Value, json};

use super::asks::Source;
use super::events::short_hash;
use super::{Core, Ending, MAX_UNSENT, Pointer, Stage, TaskState};
use crate::action::{Action, Kind};
use crate::effect::{self, BarState};
use crate::observed::Observed;
use crate::{controls, safety};

/// Shown when no more actions can be accepted. Names are never forgotten, so only a new core helps.
const RESTART: &str = "Restart Maximus to carry on";

/// Shown when the server lost the request together with the connection.
const ASK_AGAIN: &str = "That did not get through. Please ask again";

/// Shown from the end of a long silence until the server answers something newer.
const UNREACHABLE: &str = "Maximus cannot reach its server";
const UNREACHABLE_ASK_AGAIN: &str = "Maximus cannot reach its server. Please ask again";

/// What is known about the end of an action, besides how it ended.
#[derive(Clone, Debug, Default)]
pub(super) struct Known {
    /// The last picture before it ended, if the app said which one. Only a later one can show what the action did. Without
    /// it, that is one after the newest.
    pub frame: Option<u64>,
    pub facts: Option<Value>,
    /// The control that was really there.
    pub target: Option<Value>,
    /// It types or presses a key, and no text field had the keyboard.
    pub no_field: bool,
    /// Which check found another control than the one that was meant.
    pub check: Option<&'static str>,
    /// It ran, or may have, and the control said that it does something serious.
    pub serious: Option<bool>,
}

impl Known {
    /// For a step whose control was read and is not off limits.
    pub(super) fn of(action: &Action, seen: &Observed) -> Self {
        let types = matches!(action.kind, Kind::Type { .. } | Kind::Key { .. });
        let is_on_a_control = types || matches!(action.kind, Kind::Click { .. } | Kind::Drag { .. });
        Self {
            frame: None,
            facts: None,
            target: (is_on_a_control && seen.at.found).then(|| controls::named(&seen.at)),
            no_field: types && !safety::takes_text(&seen.at),
            check: None,
            serious: None,
        }
    }

    /// What failed without having begun did nothing.
    fn serious_if(&self, ending: Ending) -> Option<bool> {
        self.serious.or((ending == Ending::Failed).then_some(false))
    }
}

impl Ending {
    fn status(self) -> &'static str {
        match self {
            Self::Done => "done",
            Self::Denied => "denied",
            Self::Refused => "refused",
            Self::Stale => "stale",
            Self::Cancelled => "cancelled",
            Self::Failed => "failed",
            Self::Unknown => "unknown",
        }
    }
}

impl Core {
    /// Records how an accepted action ended, and reports it.
    pub(super) fn settle(&mut self, id: &str, ending: Ending, reason: &str) {
        self.settle_with(id, ending, reason, &Known::default());
    }

    pub(super) fn settle_with(&mut self, id: &str, ending: Ending, reason: &str, known: &Known) {
        self.names.insert(short_hash(id), Some((ending, known.serious_if(ending))));
        if self.is_here(id) {
            // The server did not propose it, so it gets no result.
            return self.end_here(ending);
        }
        if !self.online {
            self.ended_offline.push_back(id.to_owned());
            if self.ended_offline.len() > MAX_UNSENT {
                self.ended_offline.pop_front();
            }
        }
        self.send_result_with(id, ending, reason, known);
    }

    pub(super) fn send_result(&mut self, id: &str, ending: Ending, reason: &str) {
        self.send_result_with(id, ending, reason, &Known::default());
    }

    pub(super) fn send_result_with(&mut self, id: &str, ending: Ending, reason: &str, known: &Known) {
        let mut payload = json!({"v": 1, "epoch": self.epoch, "id": id, "status": ending.status()});
        if let Some(fields) = payload.as_object_mut() {
            if let Some(newest) = self.frames.values().max() {
                let last = known.frame.map_or(*newest, |frame| frame.min(*newest));
                fields.insert("frame".to_owned(), json!(last));
            }
            if !reason.is_empty() {
                fields.insert("reason".to_owned(), json!(reason));
            }
            if let Some(target) = &known.target {
                fields.insert("target".to_owned(), target.clone());
            }
            if let Some(check) = known.check {
                fields.insert("check".to_owned(), json!(check));
            }
            if let Some(serious) = known.serious_if(ending) {
                fields.insert("serious".to_owned(), json!(serious));
            }
            if let Some(facts) = &known.facts {
                fields.insert("now".to_owned(), facts.clone());
            }
            if known.no_field {
                fields.insert("no_field".to_owned(), json!(true));
            }
        }
        self.send("maximus.result", payload);
    }

    pub(super) fn control(&mut self, event: &str) {
        self.send("maximus.control", json!({"v": 1, "epoch": self.epoch, "event": event}));
    }

    /// Keeps messages while the connection is down, so the server still learns how things ended.
    pub(super) fn send(&mut self, track: &str, payload: Value) {
        let effect = effect::send(track, payload);
        if self.online {
            self.out.push(effect);
            return;
        }
        self.unsent.push_back(effect);
        if self.unsent.len() > MAX_UNSENT {
            self.unsent.pop_front();
        }
    }

    pub(super) fn send_typed(&mut self, text: &str) {
        self.send("maximus.typed", json!({"v": 1, "epoch": self.epoch, "ask": self.asks.newest(), "text": text}));
    }

    pub(super) fn send_asked(&mut self, ask: u64, source: Source) {
        let mut payload = json!({"v": 1, "epoch": self.epoch, "event": "asked", "ask": ask});
        let from = match source {
            Source::Typed => None,
            Source::Speech => Some("speech"),
            Source::Resume => Some("resume"),
        };
        if let (Some(fields), Some(from)) = (payload.as_object_mut(), from) {
            fields.insert("from".to_owned(), json!(from));
        }
        self.send("maximus.control", payload);
    }

    pub(super) fn send_view(&mut self, view: &str) {
        self.send("maximus.view", json!({"v": 1, "epoch": self.epoch, "view": view}));
    }

    /// "This one" can mean something that the pointer rested on before the server was listening.
    pub(super) fn send_pointer(&mut self) {
        if let Some(Pointer { at, display, x, y }) = self.pointer.clone() {
            let payload = json!({"v": 1, "epoch": self.epoch, "at": at, "display": display, "x": x, "y": y});
            self.send("maximus.pointer", payload);
        }
    }

    /// Introduces the core on a new connection, then sends what could not be sent before.
    /// `resume` works like a password: it goes into this one message and is not kept.
    pub(super) fn say_hello(&mut self, resume: Option<&str>) {
        self.tell_epoch();
        let ended = std::mem::take(&mut self.ended_offline);
        let under_way = self.running.iter().map(|r| &r.action).chain(self.queue.iter().map(|i| &i.action));
        // The server never heard of a step that the device began by itself.
        let known = |id: &String| !self.is_here(id);
        let waiting: Vec<String> = ended.into_iter().chain(under_way.map(|a| a.id.clone())).filter(known).collect();
        let mut payload = json!({"v": 1, "epoch": self.epoch, "waiting": waiting, "untargeted_type": true});
        if let (Some(fields), Some(resume)) = (payload.as_object_mut(), resume) {
            fields.insert("resume".to_owned(), json!(resume));
        }
        self.send("maximus.hello", payload);
        self.send_wishes();
        self.asks.wait_again(self.now);
        // A request that was settled before it could be sent is not sent any more.
        let is_wanted = |ask: &Value| self.asks.is_unsettled(ask.as_u64());
        self.unsent.retain(|effect| effect.pointer("/payload/ask").is_none_or(is_wanted));
        // A number can get lost with the connection. Without it, the server could not answer the words.
        let waiting: Vec<_> = self.unsent.iter().filter_map(|e| e.pointer("/payload/ask")?.as_u64()).collect();
        let lost: Vec<_> = self.asks.not_typed().filter(|(ask, _)| !waiting.contains(ask)).collect();
        lost.into_iter().for_each(|(ask, source)| self.send_asked(ask, source));
        self.out.extend(std::mem::take(&mut self.unsent));
    }

    /// The app marks its own messages with this number, so it comes before anything sent under it.
    pub(super) fn tell_epoch(&mut self) {
        if self.told_epoch != Some(self.epoch) {
            self.told_epoch = Some(self.epoch);
            self.out.push(effect::epoch(self.epoch));
        }
    }

    pub(super) fn end_takeover(&mut self) {
        if std::mem::take(&mut self.takeover_sent) {
            self.control("resume");
        }
    }

    /// Tells the app only what changed about the bar, the picture and the next wake-up.
    pub(super) fn refresh(&mut self) {
        let bar = self.bar();
        if self.shown_bar.as_ref() != Some(&bar) {
            self.out.push(effect::bar(bar.0, &bar.1));
            self.shown_bar = Some(bar);
        }
        self.refresh_pictures();
        self.schedule();
    }

    fn bar(&self) -> (BarState, String) {
        if !self.online {
            return (BarState::Offline, "Connection lost. Nothing is running".to_owned());
        }
        if let Some(approval) = self.question() {
            return (BarState::Review, approval.summary.clone());
        }
        if self.last_input.is_some() && self.has_work() {
            return (BarState::Paused, "You took over".to_owned());
        }
        // What the server hears changes the bar only, and only as long as the person wants an answer to it.
        let heard = self.heard.as_ref().filter(|(ask, _)| self.asks.is_unsettled(Some(*ask)));
        let task = self.task.as_ref().filter(|t| t.state != TaskState::Finished).map_or("", |t| t.title.as_str());
        let title = heard.map(|(_, title)| title.as_str()).filter(|title| !title.is_empty());
        let text = match () {
            () if self.names_used_up() => RESTART,
            () if self.unreachable && self.ask_again => UNREACHABLE_ASK_AGAIN,
            () if self.unreachable => UNREACHABLE,
            () if self.ask_again => ASK_AGAIN,
            () if title.is_some() => title.unwrap_or_default(),
            () if self.reply.is_empty() => task,
            () => &self.reply,
        };
        let state = match () {
            () if self.has_steps() => BarState::Working,
            () if heard.is_some() => BarState::Listening,
            () if self.has_work() => BarState::Working,
            () if self.asks.is_speaking() => BarState::Listening,
            () => BarState::Idle,
        };
        (state, text.to_owned())
    }

    fn schedule(&mut self) {
        let first = self.queue.front().and_then(|item| match &item.stage {
            Stage::Waiting { until, .. } | Stage::Checking { until, .. } => Some(*until),
            Stage::Asking => None,
        });
        let carries_on = self.last_input.map(|last| last.saturating_add(self.settings.resume_after_ms));
        let limit = if self.is_silent() { self.longest_silence() } else { self.settings.request_idle_ms };
        let left = limit.saturating_sub(self.silent_ms);
        let due = [
            first,
            self.held_by_voice(),
            carries_on,
            self.asks.next_due(self.settings.request_wait_ms, self.is_silent()),
            self.silence_counts().then(|| self.now.saturating_add(left)),
            self.running.as_ref().map(|r| r.until),
            self.live_view_ends(),
            self.wishes.due().filter(|_| self.online && self.linked),
        ];
        let Some(next) = due.into_iter().flatten().filter(|at| *at > self.now).min() else { return };
        // An earlier wake-up is already on its way, and what is left is asked for then.
        if self.wake_at.is_none_or(|at| at <= self.now || next < at) {
            self.wake_at = Some(next);
            self.out.push(effect::wake(next));
        }
    }
}
