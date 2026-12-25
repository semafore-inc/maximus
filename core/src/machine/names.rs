//! The names of the controls in a picture. The core decides whether a list may go to the server and keeps none of it, so
//! no name can change anything here.

use std::collections::VecDeque;

use serde_json::{Value, json};

use super::Core;
use crate::controls;

/// How long a list may follow a picture that is not the newest one of its display any more.
const LATE_MS: u64 = 5_000;
/// Pictures that a list could still belong to.
const MAX_PICTURES: usize = 1_024;

#[derive(Debug)]
struct Picture {
    frame: u64,
    display: u64,
    reported: u64,
    is_named: bool,
}

#[derive(Debug, Default)]
pub(super) struct Names {
    /// The server on this connection asked for them.
    asked_for: bool,
    pictures: VecDeque<Picture>,
}

impl Names {
    /// Nobody asked for names on a new connection yet.
    pub(super) fn connect(&mut self) {
        self.asked_for = false;
    }

    pub(super) fn meet(&mut self, ready: &Value) {
        self.asked_for = ready.get("names") == Some(&Value::Bool(true));
    }

    /// Whatever is read from now on may not fit the pictures from before.
    pub(super) fn forget_pictures(&mut self) {
        self.pictures.clear();
    }

    /// The newest picture of a display. Its number is higher than any before it.
    pub(super) fn report(&mut self, frame: u64, display: u64, now: u64) {
        if self.pictures.iter().any(|p| p.frame == frame) {
            return;
        }
        // Only the newest picture of a display has no end.
        self.pictures.retain(|p| p.display != display || now.saturating_sub(p.reported) <= LATE_MS);
        self.pictures.push_back(Picture { frame, display, reported: now, is_named: false });
        if self.pictures.len() > MAX_PICTURES {
            self.pictures.pop_front();
        }
    }

    /// The picture with this number, if a list may still follow it and none has.
    fn waiting(&mut self, frame: u64, now: u64) -> Option<&mut Picture> {
        let place = self.pictures.iter().position(|p| p.frame == frame)?;
        let display = self.pictures.get(place)?.display;
        let is_newest = !self.pictures.iter().skip(place).skip(1).any(|p| p.display == display);
        self.pictures.get_mut(place).filter(|p| !p.is_named && (is_newest || now.saturating_sub(p.reported) <= LATE_MS))
    }
}

impl Core {
    /// The app should read the controls now. Only a request needs them, also in the live view.
    pub(super) fn wants_names(&self) -> bool {
        self.names_of_controls.asked_for && self.shows_request()
    }

    /// Sends a list on, if it is whole and belongs to a picture that the server got.
    pub(super) fn controls_named(&mut self, event: &Value) {
        if !self.wants_names() || event.get("complete") != Some(&Value::Bool(true)) {
            return;
        }
        let Some(frame) = event.get("frame").and_then(Value::as_u64) else { return };
        let Some(picture) = self.names_of_controls.waiting(frame, self.now) else { return };
        let Some(controls) = event.get("controls").and_then(controls::list) else { return };
        let list = json!({"v": 1, "epoch": self.epoch, "frame": frame, "controls": controls});
        if list.to_string().len() <= controls::MAX_BYTES {
            picture.is_named = true;
            self.send("maximus.names", list);
        }
    }
}
