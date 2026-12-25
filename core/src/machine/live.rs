//! The live view: the screen is also sent while there is no request, if the person chose that. It starts nothing.
//!
//! It stops when the person pauses, when the screen or the connection goes away, and when the server does not confirm
//! what it saw. After that last one, only an answer to the person brings it back.

use std::collections::VecDeque;

use serde_json::Value;

use super::Core;
use crate::effect::{self, Pictures, View, Why};
use crate::settings::{MAX_RATE, Settings};
use crate::text::shortened;

/// Pictures that the server has not confirmed yet. The setting for the longest wait lets fewer than this pass.
const MAX_UNCONFIRMED: usize = 4_096;
const MAX_PLACE: usize = 200;

#[derive(Debug, Default)]
pub(super) struct Live {
    /// The person paused every picture. Not set until the app said so or not.
    paused: Option<bool>,
    /// The screen is locked or asleep. Not set until the app said so or not.
    away: Option<bool>,
    /// The server on this connection knows the live view. Not set until it said so or not.
    known: Option<bool>,
    /// The most pictures a second that it wants.
    server_rate: Option<u64>,
    /// Where the connection leads, in the app's words.
    place: Option<String>,
    /// It stopped because the server was silent, and the server has answered nothing since.
    lapsed: bool,
    /// How long the server has been behind, counted while the live view runs.
    behind_ms: u64,
    /// The pictures after the newest confirmed one, and when each was reported.
    unconfirmed: VecDeque<(u64, u64)>,
    newest: Option<u64>,
}

impl Live {
    /// No picture may leave the computer, not even for a request.
    pub(super) fn is_blocked(&self) -> bool {
        self.paused == Some(true) || self.away == Some(true)
    }

    pub(super) fn is_known(&self) -> bool {
        self.known == Some(true)
    }

    pub(super) fn lapse(&mut self) {
        self.lapsed = true;
    }

    /// The server answered the person, so it is there again.
    pub(super) fn come_back(&mut self) {
        if std::mem::take(&mut self.lapsed) {
            self.behind_ms = 0;
        }
    }

    pub(super) fn connect(&mut self, place: Option<&str>) {
        self.known = None;
        self.server_rate = None;
        self.place = place.map(|place| shortened(place, MAX_PLACE)).filter(|place| !place.trim().is_empty());
    }

    /// The time the server was behind stays, so that a new connection gives a silent one no more of it.
    pub(super) fn disconnect(&mut self) {
        self.connect(None);
        self.forget_pictures();
    }

    fn forget_pictures(&mut self) {
        self.unconfirmed.clear();
        self.newest = None;
    }

    pub(super) fn meet(&mut self, ready: &Value) {
        self.known = Some(ready.get("live") == Some(&Value::Bool(true)));
        self.server_rate = rate(ready).or(self.server_rate);
    }

    pub(super) fn report(&mut self, frame: u64, now: u64) {
        if self.newest.is_some_and(|newest| frame <= newest) {
            return;
        }
        self.newest = Some(frame);
        self.unconfirmed.push_back((frame, now));
        if self.unconfirmed.len() > MAX_UNCONFIRMED {
            self.unconfirmed.pop_front();
        }
    }

    /// The server is as far behind as the first picture that it has not seen is old.
    fn confirm(&mut self, frame: u64, now: u64) {
        if self.newest.is_none_or(|newest| frame > newest) {
            return;
        }
        let before = self.unconfirmed.len();
        while self.unconfirmed.front().is_some_and(|(number, _)| *number <= frame) {
            self.unconfirmed.pop_front();
        }
        match self.unconfirmed.front() {
            None if self.newest == Some(frame) => self.behind_ms = 0,
            Some((_, reported)) if self.unconfirmed.len() < before => {
                self.behind_ms = self.behind_ms.min(now.saturating_sub(*reported));
            }
            _ => {}
        }
    }

    /// Why the live view does not run, although the person chose it.
    fn why_not(&self, online: bool) -> Option<Why> {
        match self.known {
            _ if self.paused == Some(true) => Some(Why::Paused),
            _ if self.away == Some(true) => Some(Why::Unavailable),
            _ if !online => Some(Why::Offline),
            // A new core does not know whether the screen is locked, or whether the person paused before.
            _ if self.paused.is_none() || self.away.is_none() => Some(Why::NotReady),
            None => Some(Why::NotReady),
            Some(false) => Some(Why::Unsupported),
            Some(true) => self.lapsed.then_some(Why::Silent),
        }
    }

    fn rate(&self, settings: &Settings) -> u64 {
        settings.live_rate.min(self.server_rate.unwrap_or(MAX_RATE))
    }
}

fn rate(message: &Value) -> Option<u64> {
    message.get("rate").and_then(Value::as_u64).map(|rate| rate.clamp(1, MAX_RATE))
}

impl Core {
    fn is_live_chosen(&self) -> bool {
        self.settings.view == View::Live
    }

    pub(super) fn live_view_runs(&self) -> bool {
        self.is_live_chosen() && self.live.why_not(self.online).is_none()
    }

    /// Time passed in which nothing changed.
    pub(super) fn count_behind(&mut self, passed: u64) {
        if self.live_view_runs() {
            self.live.behind_ms = self.live.behind_ms.saturating_add(passed);
        }
    }

    /// Ends the live view if the server confirmed no picture for too long. While a request is open, that one has its
    /// own time.
    pub(super) fn expire_live_view(&mut self) {
        if self.live_view_runs() && self.live.behind_ms >= self.settings.live_wait_ms {
            self.live.lapse();
            self.unreachable |= !self.asks.is_open();
        }
    }

    /// When that will be, if nothing comes.
    pub(super) fn live_view_ends(&self) -> Option<u64> {
        let left = self.settings.live_wait_ms.saturating_sub(self.live.behind_ms);
        self.live_view_runs().then(|| self.now.saturating_add(left))
    }

    pub(super) fn seen(&mut self, message: &Value) {
        if !self.is_current(message) {
            return;
        }
        if let Some(frame) = message.get("frame").and_then(Value::as_u64) {
            self.live.confirm(frame, self.now);
        }
        self.live.server_rate = rate(message).or(self.live.server_rate);
    }

    /// The person paused, or the screen is locked, asleep or back. What cannot be understood counts as away.
    pub(super) fn screen(&mut self, event: &Value) {
        let before = [self.live.paused, self.live.away];
        self.live.paused = event.get("paused").map(|paused| paused != &Value::Bool(false)).or(self.live.paused);
        self.live.away = event.get("available").map(|available| available != &Value::Bool(true)).or(self.live.away);
        let after = [self.live.paused, self.live.away];
        if before.iter().zip(after).any(|(before, after)| after == Some(true) && *before != after) {
            // Nobody can see what a step does now, and what was asked before is not picked up again later.
            self.asks.settle_all();
            self.drop_settled("screen_off");
            self.live.forget_pictures();
            self.look_again();
        }
    }

    /// What the app is told about the pictures now.
    pub(super) fn pictures(&self) -> Pictures {
        let view = match () {
            () if self.live_view_runs() => Some(View::Live),
            () if self.shows_request() => Some(View::Request),
            () => None,
        };
        Pictures {
            view,
            why: self.live.why_not(self.online).filter(|_| self.is_live_chosen()),
            place: self.live.place.clone().filter(|_| view.is_some()),
            rate: (view == Some(View::Live)).then(|| self.live.rate(&self.settings)),
            names: self.wants_names(),
        }
    }

    /// Tells the app and the server what changed about the pictures. The server hears it before the first one, and the
    /// app stops them before anything else.
    pub(super) fn refresh_pictures(&mut self) {
        let pictures = self.pictures();
        let view = pictures.view;
        if view.is_some() {
            self.tell_view(view);
        }
        if pictures != self.shown_pictures {
            self.out.push(effect::capture(&pictures));
            let starts = view.is_some() && self.shown_pictures.view.is_none();
            self.shown_pictures = pictures;
            if starts {
                self.send_pointer();
            }
        }
        if view.is_none() {
            // Without pictures, nothing says whether the screen still looks like the last one.
            self.names_of_controls.forget_pictures();
            self.tell_view(view);
        }
    }

    fn tell_view(&mut self, view: Option<View>) {
        if !self.online || !self.live.is_known() {
            self.told_view = None;
        } else if self.told_view != Some(view) {
            self.told_view = Some(view);
            self.send_view(view.map_or("off", View::name));
        }
    }
}
