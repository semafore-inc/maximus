//! What the server and the person are told.

use serde_json::{Value, json};

use super::events::short_hash;
use super::{Core, Ending, MAX_UNSENT, Stage, TaskState};
use crate::effect::{self, BarState};

/// Shown when no more actions can be accepted. Names are never forgotten, so only a new core helps.
const RESTART: &str = "Restart Maximus to carry on";

/// Shown when the server lost the request together with the connection.
const ASK_AGAIN: &str = "The connection was lost. Please ask again";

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
        self.names.insert(short_hash(id), Some(ending));
        if !self.online {
            self.ended_offline.push_back(id.to_owned());
            if self.ended_offline.len() > MAX_UNSENT {
                self.ended_offline.pop_front();
            }
        }
        self.send_result(id, ending, reason);
    }

    pub(super) fn send_result(&mut self, id: &str, ending: Ending, reason: &str) {
        let mut payload = json!({"v": 1, "epoch": self.epoch, "id": id, "status": ending.status()});
        if let Some(fields) = payload.as_object_mut() {
            if let Some(newest) = self.frames.values().max() {
                fields.insert("frame".to_owned(), json!(newest));
            }
            if !reason.is_empty() {
                fields.insert("reason".to_owned(), json!(reason));
            }
        }
        self.send("maximus.result", payload);
    }

    pub(super) fn control(&mut self, event: &str) {
        self.send("maximus.control", json!({"v": 1, "epoch": self.epoch, "event": event}));
    }

    /// Keeps messages while the connection is down, so the server still learns how things ended.
    fn send(&mut self, track: &str, payload: Value) {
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

    pub(super) fn send_asked(&mut self) {
        self.send("maximus.control", json!({"v": 1, "epoch": self.epoch, "event": "asked", "ask": self.asks.newest()}));
    }

    /// Introduces the core on a new connection, then sends what could not be sent before.
    /// `resume` works like a password: it goes into this one message and is not kept.
    pub(super) fn say_hello(&mut self, resume: Option<&str>) {
        self.tell_epoch();
        let ended = std::mem::take(&mut self.ended_offline);
        let under_way = self.running.iter().map(|r| &r.action).chain(self.queue.iter().map(|i| &i.action));
        let waiting: Vec<String> = ended.into_iter().chain(under_way.map(|a| a.id.clone())).collect();
        let mut payload = json!({"v": 1, "epoch": self.epoch, "waiting": waiting});
        if let (Some(fields), Some(resume)) = (payload.as_object_mut(), resume) {
            fields.insert("resume".to_owned(), json!(resume));
        }
        self.send("maximus.hello", payload);
        self.asks.wait_again(self.now, self.settings.request_wait_ms);
        self.silent_ms = 0;
        // A request that was settled before it could be sent is not sent any more.
        let is_wanted = |ask: &Value| self.asks.is_unsettled(ask.as_u64());
        self.unsent.retain(|effect| effect.pointer("/payload/ask").is_none_or(is_wanted));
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
        let capturing = self.wants_pictures();
        if capturing != self.capturing {
            self.out.push(effect::capture(capturing));
            self.capturing = capturing;
        }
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
        let title = self.task.as_ref().filter(|t| t.state != TaskState::Finished).map_or("", |t| t.title.as_str());
        let text = match () {
            () if self.names_used_up() => RESTART,
            () if self.ask_again => ASK_AGAIN,
            () if self.reply.is_empty() => title,
            () => &self.reply,
        };
        let listening = self.asks.is_speaking() || self.task.as_ref().is_some_and(|t| t.state == TaskState::Listening);
        let state = match (self.has_work(), listening) {
            (true, _) => BarState::Working,
            (false, true) => BarState::Listening,
            (false, false) => BarState::Idle,
        };
        (state, text.to_owned())
    }

    /// The screen is sent only while there is a request.
    fn wants_pictures(&self) -> bool {
        self.online && self.asks.is_open()
    }

    fn schedule(&mut self) {
        let first = self.queue.front().and_then(|item| match &item.stage {
            Stage::Waiting { until, .. } | Stage::Checking { until, .. } => Some(*until),
            Stage::Asking { .. } => None,
        });
        let carries_on = self.last_input.map(|last| last.saturating_add(self.settings.resume_after_ms));
        let left = self.settings.request_idle_ms.saturating_sub(self.silent_ms);
        let due = [
            first,
            carries_on,
            self.asks.next_due(),
            self.silence_counts().then(|| self.now.saturating_add(left)),
            self.running.as_ref().map(|r| r.until),
        ];
        let Some(next) = due.into_iter().flatten().filter(|at| *at > self.now).min() else { return };
        // An earlier wake-up is already on its way, and what is left is asked for then.
        if self.wake_at.is_none_or(|at| at <= self.now || next < at) {
            self.wake_at = Some(next);
            self.out.push(effect::wake(next));
        }
    }
}
