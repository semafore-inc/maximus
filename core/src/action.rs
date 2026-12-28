//! Proposed actions. Only the fields the contract names are kept, so nothing the core has not judged reaches the app.

use serde_json::{Map, Value, json};

use crate::apps;
use crate::keys::Chord;
use crate::requested::Requested;
use crate::text;

const MAX_ID: usize = 128;
const MAX_TEXT: usize = 20_000;
const MAX_LABEL: usize = 500;
/// Thousandths of the display, so at most one display at a time.
const MAX_SCROLL: f64 = 1000.0;
const MAX_IDS: usize = 256;

/// What the server says it is aiming at. It is a hint to compare with the real control, never a fact.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Target {
    /// The words on the control.
    pub label: String,
    /// What sort of control it is.
    pub role: String,
}

/// What a click or a drag acts on. For a click, both points are the same.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Spot {
    display: u64,
    at: Point,
    end: Point,
}

/// A point on a display, from 0 to 1000 each way.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Point {
    /// Across.
    pub x: f64,
    /// Down.
    pub y: f64,
}

/// What an action does.
#[derive(Clone, Debug, PartialEq)]
pub enum Kind {
    /// Something drawn on top of the screen.
    Draw {
        /// `point`, `highlight`, `circle`, `arrow` or `note`.
        name: &'static str,
        /// Checked fields for the overlay.
        fields: Map<String, Value>,
    },
    /// Removes drawings.
    Clear {
        /// Which ones. Without it, all of them.
        ids: Option<Vec<String>>,
    },
    /// A click of any kind.
    Click {
        /// `click`, `double_click` or `right_click`.
        name: &'static str,
        /// Where.
        at: Point,
        /// The control it should land on.
        target: Target,
    },
    /// Press at one place and let go at another.
    Drag {
        /// Start.
        from: Point,
        /// End.
        to: Point,
        /// The thing being dragged.
        target: Target,
    },
    /// Scrolls the area under a point.
    Scroll {
        /// Where.
        at: Point,
        /// Sideways distance.
        dx: f64,
        /// Up or down distance.
        dy: f64,
    },
    /// Types text into the focused control.
    Type {
        /// Exactly what is typed.
        text: String,
        /// The control that should have the focus. Without it, the text goes only to a control that takes text.
        target: Option<Target>,
    },
    /// Presses a key combination.
    Key {
        /// The combination.
        chord: Chord,
    },
    /// Opens or switches to an app.
    OpenApp {
        /// Its name.
        app: String,
    },
}

/// One proposed step.
#[derive(Clone, Debug, PartialEq)]
pub struct Action {
    /// Unique name. The core runs it at most once.
    pub id: String,
    /// The task it belongs to.
    pub task: String,
    /// The Stop count it was proposed under.
    pub epoch: u64,
    /// The version of the request it was proposed for.
    pub rev: u64,
    /// The newest request of the person it belongs to. Without it, the action is stale.
    pub ask: Option<u64>,
    /// The picture it was based on.
    pub frame: u64,
    /// The display that picture shows.
    pub display: u64,
    /// The person had not finished speaking.
    pub from_partial: bool,
    /// The server says this part of the request is clear, although the person is still speaking.
    pub clause_clear: bool,
    /// The message that the person asked for, if this step sends it.
    pub requested: Option<Requested>,
    /// What it does.
    pub kind: Kind,
}

/// Why a message is not an action the core can use.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Malformed {
    /// Present when the message at least had a usable name to answer to.
    pub id: Option<String>,
    pub reason: &'static str,
}

type Fields = Map<String, Value>;

fn coordinate(fields: &Fields, name: &str) -> Option<f64> {
    fields.get(name)?.as_f64().filter(|v| (0.0..=1000.0).contains(v))
}

fn point(fields: &Fields, x: &str, y: &str) -> Option<Point> {
    Some(Point { x: coordinate(fields, x)?, y: coordinate(fields, y)? })
}

fn distance(fields: &Fields, name: &str) -> Option<f64> {
    match fields.get(name) {
        None => Some(0.0),
        Some(v) => v.as_f64().filter(|v| v.abs() <= MAX_SCROLL),
    }
}

fn short_text(value: &Value, max: usize) -> Option<String> {
    value.as_str().filter(|s| s.chars().count() <= max).map(str::to_owned)
}

fn target(fields: &Fields) -> Option<Target> {
    let given = fields.get("target")?.as_object()?;
    let part = |name: &str| given.get(name).map_or(Some(String::new()), |v| short_text(v, MAX_LABEL));
    Some(Target { label: part("label")?, role: part("role")? })
}

fn drawing(name: &'static str, fields: &Fields) -> Option<Kind> {
    let needed: &[&str] = match name {
        "arrow" => &["x", "y", "x2", "y2"],
        "note" => &["text"],
        _ => &["x", "y"],
    };
    if needed.iter().any(|n| !fields.contains_key(*n)) {
        return None;
    }
    let allowed: &[&str] = match name {
        "arrow" => &["x", "y", "x2", "y2"],
        "note" => &["x", "y"],
        _ => &["x", "y", "w", "h"],
    };
    let mut kept = Map::new();
    for name in allowed.iter().filter(|n| fields.contains_key(**n)) {
        kept.insert((*name).to_owned(), json!(coordinate(fields, name)?));
    }
    if let Some(value) = fields.get("text") {
        kept.insert("text".to_owned(), Value::String(text::visible(&short_text(value, MAX_TEXT)?)));
    }
    Some(Kind::Draw { name, fields: kept })
}

fn cleared(fields: &Fields) -> Option<Kind> {
    let Some(value) = fields.get("ids") else {
        return Some(Kind::Clear { ids: None });
    };
    let list = value.as_array().filter(|l| l.len() <= MAX_IDS)?;
    let ids = list.iter().map(|v| short_text(v, MAX_ID)).collect::<Option<Vec<_>>>()?;
    Some(Kind::Clear { ids: Some(ids) })
}

fn typed(fields: &Fields) -> Option<Kind> {
    let text = short_text(fields.get("text")?, MAX_TEXT).filter(|t| !t.is_empty())?;
    // Escape sequences, backspaces and the like are key presses, not text.
    if text.chars().any(|c| c.is_control() && c != '\t' && !text::is_line_break(c)) {
        return None;
    }
    // Without one, only the control that has the keyboard counts. One that is there has to be right.
    let target = if fields.contains_key("target") { Some(target(fields)?) } else { None };
    Some(Kind::Type { text, target })
}

fn chord(fields: &Fields) -> Option<Kind> {
    let names = fields.get("keys")?.as_array()?.iter().map(Value::as_str).collect::<Option<Vec<_>>>()?;
    Some(Kind::Key { chord: Chord::parse(&names)? })
}

fn kind(name: &str, fields: &Fields) -> Result<Kind, &'static str> {
    let click = |name| Some(Kind::Click { name, at: point(fields, "x", "y")?, target: target(fields)? });
    let parsed = match name {
        "point" => drawing("point", fields),
        "highlight" => drawing("highlight", fields),
        "circle" => drawing("circle", fields),
        "arrow" => drawing("arrow", fields),
        "note" => drawing("note", fields),
        "clear" => cleared(fields),
        "click" => click("click"),
        "double_click" => click("double_click"),
        "right_click" => click("right_click"),
        "drag" => (|| {
            let (from, to) = (point(fields, "x", "y")?, point(fields, "x2", "y2")?);
            Some(Kind::Drag { from, to, target: target(fields)? })
        })(),
        "scroll" => (|| {
            let (dx, dy) = (distance(fields, "dx")?, distance(fields, "dy")?);
            Some(Kind::Scroll { at: point(fields, "x", "y")?, dx, dy })
        })(),
        "type" => typed(fields),
        "key" => chord(fields),
        "open_app" => {
            let app = fields.get("app").and_then(|v| short_text(v, MAX_LABEL)).ok_or("bad_fields")?;
            // A path or an address never reaches the app, not even to be looked up.
            let app = app.trim().to_owned();
            return if apps::is_a_name(&app) { Ok(Kind::OpenApp { app }) } else { Err("not_an_app_name") };
        }
        _ => return Err("unknown_kind"),
    };
    parsed.ok_or("bad_fields")
}

/// A name short enough to keep and echo.
pub(crate) fn name(value: Option<&Value>) -> Option<String> {
    value.and_then(|v| short_text(v, MAX_ID)).filter(|s| !s.is_empty())
}

impl Action {
    pub(crate) fn parse(message: &Value) -> Result<Self, Malformed> {
        let nothing = Malformed { id: None, reason: "bad_fields" };
        let fields = message.as_object().ok_or(nothing.clone())?;
        let id = name(fields.get("id")).ok_or(nothing)?;
        let bad = |reason| Malformed { id: Some(id.clone()), reason };
        if fields.get("v").and_then(Value::as_u64) != Some(1) {
            return Err(bad("unknown_version"));
        }
        let number = |n: &str| fields.get(n).and_then(Value::as_u64).ok_or(bad("bad_fields"));
        let kind_name = fields.get("kind").and_then(Value::as_str).ok_or(bad("unknown_kind"))?;
        Ok(Self {
            task: name(fields.get("task")).ok_or(bad("bad_fields"))?,
            epoch: number("epoch")?,
            rev: number("rev")?,
            ask: fields.get("ask").and_then(Value::as_u64),
            frame: number("frame")?,
            display: number("display")?,
            // Anything but a clear "no" counts as unfinished speech.
            from_partial: fields.get("from_partial").is_some_and(|v| v != &Value::Bool(false)),
            clause_clear: fields.get("clause_clear") == Some(&Value::Bool(true)),
            requested: Requested::parse(fields.get("requested")),
            kind: kind(kind_name, fields).map_err(bad)?,
            id,
        })
    }

    /// The contract's name for this kind.
    pub(crate) fn kind_name(&self) -> &'static str {
        match &self.kind {
            Kind::Draw { name, .. } | Kind::Click { name, .. } => name,
            Kind::Clear { .. } => "clear",
            Kind::Drag { .. } => "drag",
            Kind::Scroll { .. } => "scroll",
            Kind::Type { .. } => "type",
            Kind::Key { .. } => "key",
            Kind::OpenApp { .. } => "open_app",
        }
    }

    /// The action as the app should carry it out, built only from checked fields.
    pub(crate) fn to_json(&self) -> Value {
        let mut out = match &self.kind {
            Kind::Draw { fields, .. } => fields.clone(),
            Kind::Clear { ids } => ids.iter().map(|ids| ("ids".to_owned(), json!(ids))).collect(),
            Kind::Click { at, target, .. } => object(json!({"x": at.x, "y": at.y, "target": target.to_json()})),
            Kind::Drag { from, to, target } => object(json!({
                "x": from.x, "y": from.y, "x2": to.x, "y2": to.y, "target": target.to_json()
            })),
            Kind::Scroll { at, dx, dy } => object(json!({"x": at.x, "y": at.y, "dx": dx, "dy": dy})),
            Kind::Type { text, target: Some(target) } => object(json!({"text": text, "target": target.to_json()})),
            Kind::Type { text, target: None } => object(json!({ "text": text })),
            Kind::Key { chord } => object(json!({"keys": chord.names()})),
            Kind::OpenApp { app } => object(json!({"app": app})),
        };
        for (name, value) in object(json!({
            "v": 1, "epoch": self.epoch, "task": self.task, "rev": self.rev, "id": self.id,
            "frame": self.frame, "display": self.display, "kind": self.kind_name(),
        })) {
            out.insert(name, value);
        }
        Value::Object(out)
    }

    /// Where a click or a drag acts. Text and keys go to what has the keyboard, and scrolling changes the spot itself.
    pub(crate) fn spot(&self) -> Option<Spot> {
        let (at, end) = match self.kind {
            Kind::Click { at, .. } => (at, at),
            Kind::Drag { from, to, .. } => (from, to),
            _ => return None,
        };
        Some(Spot { display: self.display, at, end })
    }

    pub(crate) fn target(&self) -> Option<&Target> {
        match &self.kind {
            Kind::Click { target, .. } | Kind::Drag { target, .. } => Some(target),
            Kind::Type { target, .. } => target.as_ref(),
            _ => None,
        }
    }
}

impl Spot {
    /// A model never writes quite the same place twice.
    pub(crate) fn is_near(&self, other: Self) -> bool {
        const NEAR: f64 = 20.0;
        let near = |a: Point, b: Point| (a.x - b.x).abs() <= NEAR && (a.y - b.y).abs() <= NEAR;
        self.display == other.display && near(self.at, other.at) && near(self.end, other.end)
    }
}

impl Target {
    pub(crate) fn to_json(&self) -> Value {
        json!({"label": self.label, "role": self.role})
    }
}

/// The map inside a `json!({...})` value.
pub(crate) fn object(value: Value) -> Map<String, Value> {
    match value {
        Value::Object(map) => map,
        _ => Map::new(),
    }
}
