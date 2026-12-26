//! A second reading of the rules for the live view, written from the text of the contract, never from the core.
use serde_json::{Value, json};

/// Pictures a second that both sides may name.
const MOST: u64 = 30;

/// Whether pictures are sent outside of a request, and what the app is told about it.
pub struct Live {
    chosen: bool,
    rate: u64,
    wait_ms: u64,
    paused: bool,
    unavailable: bool,
    /// The app said both of these at least once.
    told: [bool; 2],
    offline: bool,
    /// What the server said on this connection, once it said anything.
    known: Option<bool>,
    server_rate: u64,
    /// It asked for the names of controls on this connection.
    names: bool,
    /// It stopped for a silence, and nothing brought it back since.
    pub stopped: bool,
    behind: u64,
    /// Every picture of this connection since the screen was last away, with its time, and the newest confirmed one.
    pictures: Vec<(u64, u64)>,
    confirmed: Option<u64>,
}

impl Default for Live {
    fn default() -> Self {
        Self {
            chosen: false,
            rate: 10,
            wait_ms: 15_000,
            paused: false,
            unavailable: false,
            told: [false; 2],
            offline: false,
            known: None,
            server_rate: MOST,
            names: false,
            stopped: false,
            behind: 0,
            pictures: Vec::new(),
            confirmed: None,
        }
    }
}

impl Live {
    pub fn is_blocked(&self) -> bool {
        self.paused || self.unavailable
    }

    pub fn runs(&self) -> bool {
        self.why().is_none()
    }

    /// Why the live view does not run. An empty text if the person did not choose it.
    fn why(&self) -> Option<&'static str> {
        let reasons = [
            (!self.chosen, ""),
            (self.paused, "paused"),
            (self.unavailable, "unavailable"),
            (self.offline, "offline"),
            (self.known.is_none() || self.told != [true; 2], "not_ready"),
            (self.known == Some(false), "unsupported"),
            (self.stopped, "silent"),
        ];
        reasons.into_iter().find(|(holds, _)| *holds).map(|(_, why)| why)
    }

    pub fn pass(&mut self, time: u64) {
        if self.runs() {
            self.behind += time;
        }
    }

    /// True if it stops now, because the server was behind for too long.
    pub fn runs_out(&mut self) -> bool {
        let over = self.runs() && self.behind >= self.wait_ms;
        self.stopped |= over;
        over
    }

    pub fn come_back(&mut self) {
        if std::mem::take(&mut self.stopped) {
            self.behind = 0;
        }
    }

    pub fn on_settings(&mut self, settings: &Value) {
        if let Some(view) = settings.get("view") {
            self.chosen = view == "live";
        }
        if let Some(rate) = settings["live_rate"].as_u64() {
            self.rate = rate.clamp(1, MOST);
        }
    }

    pub fn on_ready(&mut self, message: &Value) {
        self.known = Some(message["live"] == true);
        self.names = message["names"] == true;
        if let Some(rate) = message["rate"].as_u64() {
            self.server_rate = rate.clamp(1, MOST);
        }
    }

    pub fn on_lost(&mut self) {
        (self.offline, self.known, self.server_rate, self.names) = (true, None, MOST, false);
        self.pictures.clear();
        self.confirmed = None;
    }

    pub fn on_up(&mut self) {
        (self.offline, self.known, self.server_rate, self.names) = (false, None, MOST, false);
    }

    /// True if the person paused or the screen went away just now.
    pub fn on_screen(&mut self, event: &Value) -> bool {
        let before = (self.paused, self.unavailable);
        if let Some(paused) = event.get("paused") {
            self.paused = paused != false;
            self.told[0] = true;
        }
        if let Some(available) = event.get("available") {
            self.unavailable = available != true;
            self.told[1] = true;
        }
        let gone = self.paused && !before.0 || self.unavailable && !before.1;
        if gone {
            self.pictures.clear();
            self.confirmed = None;
        }
        gone
    }

    pub fn on_picture(&mut self, event: &Value, now: u64) {
        let number = event["frame"].as_u64().unwrap();
        if !self.is_blocked() && self.pictures.last().is_none_or(|(newest, _)| number > *newest) {
            self.pictures.push((number, now));
        }
    }

    pub fn on_seen(&mut self, message: &Value, now: u64) {
        if let Some(rate) = message["rate"].as_u64() {
            self.server_rate = rate.clamp(1, MOST);
        }
        let (Some(number), Some((newest, _))) = (message["frame"].as_u64(), self.pictures.last()) else { return };
        if number == *newest {
            self.behind = 0;
        } else if number < *newest && self.confirmed.is_none_or(|before| number > before) {
            // A number between two pictures says nothing new if the one before was confirmed already.
            let is_new = |picture: u64| self.confirmed.is_none_or(|before| picture > before);
            let is_known = self.pictures.iter().any(|(picture, _)| *picture <= number && is_new(*picture));
            let next = self.pictures.iter().find(|(picture, _)| *picture > number);
            if is_known {
                self.behind = self.behind.min(now - next.unwrap().1);
            }
        }
        if number <= *newest {
            self.confirmed = self.confirmed.max(Some(number));
        }
    }

    /// What the app must have been told, given whether a request shows the screen.
    pub fn expected(&self, for_request: bool) -> Value {
        let mut told = json!({"on": self.runs() || for_request});
        if self.runs() {
            told["view"] = json!("live");
            told["rate"] = json!(self.rate.min(self.server_rate));
        } else if for_request {
            told["view"] = json!("request");
        }
        if self.wants_names(for_request) {
            told["names"] = json!(true);
        }
        if let Some(why) = self.why().filter(|why| !why.is_empty()) {
            told["why"] = json!(why);
        }
        told
    }

    pub fn wants_names(&self, for_request: bool) -> bool {
        self.names && for_request
    }

    /// The server hears about the pictures only if it said that it knows the live view.
    pub fn told(&self, for_request: bool) -> Option<&'static str> {
        (self.known == Some(true)).then(|| match (self.runs(), for_request) {
            (true, _) => "live",
            (_, true) => "request",
            _ => "off",
        })
    }
}
