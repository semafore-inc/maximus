//! A simple request that the device carries out by itself, such as "scroll down", so that nobody waits for a model.
//!
//! The app says which words it took for which step. The core decides whether that step may run without the server, and it
//! runs through the same checks as any other. It has to run at once. Whatever keeps it waiting gives the words to the
//! server, as if they had been typed, so this can only make a request faster and never changes what happens.

use serde_json::{Value, json};

use super::events::short_hash;
use super::{Core, Ending, Item, READY};
use crate::action::{Action, Kind, object};
use crate::text;

/// The task name and the start of the action name of such a step. The server learns neither.
const NAME: &str = "here";

/// The step that is under way, and the words that asked for it.
#[derive(Clone)]
pub(super) struct Here {
    /// The request that was made for it. The server has no part in it.
    pub ask: u64,
    pub id: String,
    text: String,
    /// What the server is told that the device did.
    told: Value,
}

impl Core {
    /// The app took these words for a simple request. `spoken` says that they are the speech that is just ending.
    pub(super) fn simple(&mut self, event: &Value) {
        let words = event.get("text").and_then(Value::as_str).unwrap_or_default().trim();
        if words.is_empty() {
            return;
        }
        let spoken = event.get("spoken") == Some(&Value::Bool(true));
        match self.own_step(event.get("action"), spoken) {
            Some(action) => self.begin_here(words, action, spoken),
            // The app sends what was said as always, and nothing has changed.
            None if spoken => {}
            None => self.typed(words),
        }
    }

    /// The step, if it may run without the server: there is nothing that the words could belong to, the person's hands
    /// are still, and the server knows what it will be told.
    fn own_step(&self, given: Option<&Value>, spoken: bool) -> Option<Action> {
        let is_alone = if spoken { self.asks.speaks_alone() } else { !self.asks.is_open() };
        let is_free = self.online && self.takes_here && !self.has_work() && self.last_input.is_none();
        if !is_alone || !is_free || self.live.is_blocked() || self.names_used_up() {
            return None;
        }
        let given = given?.as_object()?;
        let ask = self.asks.newest().saturating_add(1);
        let mut message = object(json!({"v": 1, "epoch": self.epoch, "task": NAME, "rev": 0, "ask": ask,
            "id": format!("{NAME}-{ask}"), "display": 1, "kind": given.get("kind")?}));
        // Only what moves the view. The fields are named here, so nothing else of the app's goes along.
        match given.get("kind")?.as_str()? {
            "scroll" => {
                // The page under the person's own pointer. Without it, nobody knows which one is meant.
                let pointer = self.pointer.as_ref()?;
                message.extend(object(json!({"display": pointer.display, "x": pointer.x, "y": pointer.y})));
                for name in ["dx", "dy"] {
                    message.extend(given.get(name).map(|distance| (name.to_owned(), distance.clone())));
                }
            }
            "key" => drop(message.insert("keys".to_owned(), given.get("keys")?.clone())),
            _ => return None,
        }
        let display = message.get("display").and_then(Value::as_u64)?;
        message.insert("frame".to_owned(), json!(self.frames.get(&display).copied().unwrap_or_default()));
        let action = Action::parse(&Value::Object(message)).ok()?;
        // The server may have used the name. Then it is used up, like any other.
        (!self.names.contains_key(&short_hash(&action.id))).then_some(action)
    }

    fn begin_here(&mut self, words: &str, action: Action, spoken: bool) {
        self.before_asking(true);
        if spoken {
            // These were its words, so nothing of it is left for the server to answer.
            self.asks.end_speech(self.now);
        }
        self.typed.clear();
        self.has_unheard = false;
        self.asks.typed_here(self.now);
        let ask = self.asks.newest();
        self.typed.extend(text::words(words).into_iter().map(|word| (ask, word)));
        self.names.insert(short_hash(&action.id), None);
        let mut told = action.to_json();
        for name in ["v", "epoch", "task", "rev", "id", "frame"] {
            told.as_object_mut().and_then(|fields| fields.remove(name));
        }
        if matches!(action.kind, Kind::Key { .. }) {
            told.as_object_mut().and_then(|fields| fields.remove("display"));
        }
        self.here = Some(Here { ask, id: action.id.clone(), text: words.to_owned(), told });
        self.queue.push_back(Item {
            action,
            insists: None,
            arrived: self.now,
            stage: READY,
            approved: None,
            pictured: None,
            asked: None,
            texts: Vec::new(),
            held: false,
            voice_since: None,
        });
    }

    pub(super) fn is_here(&self, id: &str) -> bool {
        self.here.as_ref().is_some_and(|here| here.id == id)
    }

    /// The server can do nothing with this request, because it is none of its own.
    pub(super) fn is_for_here(&self, ask: Option<u64>) -> bool {
        self.here.as_ref().is_some_and(|here| Some(here.ask) == ask)
    }

    /// The person does something else now, so the step would have to wait. The server gets the words instead. A step that
    /// is under way is interrupted by whoever calls this, and ends by itself.
    pub(super) fn give_here_away(&mut self) {
        let Some(id) = self.here.as_ref().map(|here| here.id.clone()) else { return };
        let before = self.queue.len();
        self.queue.retain(|item| item.action.id != id);
        if self.queue.len() < before {
            self.settle(&id, Ending::Cancelled, "");
        }
    }

    /// Stop ends it like everything else, and the server never knew of it.
    pub(super) fn forget_here(&mut self) {
        let Some(here) = self.here.take() else { return };
        self.queue.retain(|item| item.action.id != here.id);
        if self.running.take_if(|running| running.action.id == here.id).is_some() {
            self.names.insert(short_hash(&here.id), Some((Ending::Unknown, Some(false))));
        } else {
            self.names.insert(short_hash(&here.id), Some((Ending::Cancelled, None)));
        }
    }

    /// The step ended. If it ran, the server is told, so that it knows what the screen shows. If it did not, the words
    /// are a request like any other from now on.
    pub(super) fn end_here(&mut self, ending: Ending) {
        let Some(here) = self.here.take() else { return };
        if ending == Ending::Done {
            self.tell_here(&here, "done");
            self.asks.settle_here();
            return;
        }
        if ending == Ending::Unknown {
            // It may have run, and the server must not do it a second time without looking.
            self.tell_here(&here, "unknown");
        }
        if self.asks.is_here_left_behind() {
            // Sent now, the words would look newer than what the person said after them. They have moved on.
            return self.asks.settle_here();
        }
        if self.asks.give_to_server(self.now) {
            let payload = json!({"v": 1, "epoch": self.epoch, "ask": here.ask, "text": here.text});
            self.send("maximus.typed", payload);
        }
    }

    fn tell_here(&mut self, here: &Here, status: &str) {
        let payload = json!({"v": 1, "epoch": self.epoch, "event": "local", "text": here.text, "action": here.told,
            "status": status});
        self.send("maximus.control", payload);
    }
}
