//! What the server judged a step to do, and what it judged.
//!
//! The core does not judge by names here. It compares what was judged with what is really there, right before the step. A
//! judgement about anything else does not count, and one that says too little changes nothing, or makes the step ask.

use serde_json::{Map, Value, json};

use crate::action::{Action, Kind};
use crate::observed::{Observed, Place};
use crate::permit::Permit;
use crate::safety::{self, Level, Verdict};
use crate::{apps, controls, text};

/// What a step does, apart from what it is done to.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Effect {
    /// Nothing that matters.
    None,
    /// Sends, publishes or calls.
    Send,
    /// Moves money.
    Pay,
    /// Deletes for good.
    Delete,
    /// Runs or installs a program.
    Run,
    /// Grants access or signs.
    Access,
    /// Nobody could tell.
    Unclear,
}

/// What was judged. A part that is missing was not judged.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Facts {
    label: Option<String>,
    role: Option<String>,
    pub(crate) window: Option<String>,
    /// The text fields that go with the control and are not empty, sorted.
    pub(crate) fields: Option<Vec<(String, String)>>,
    /// The names of what is chosen, sorted.
    pub(crate) selected: Option<Vec<String>>,
    /// The names of the files that go out with it, sorted.
    pub(crate) files: Option<Vec<String>>,
    /// What a `type` step types, exactly.
    text: Option<String>,
    /// Where a drag ends.
    to: Option<(String, String)>,
}

/// The server's judgement of one step.
#[derive(Clone, Debug, PartialEq)]
pub struct Intent {
    effect: Effect,
    asked: bool,
    on: Facts,
}

impl Intent {
    pub(crate) fn effect(&self) -> Effect {
        self.effect
    }
}

/// What an action says about its judgement.
#[derive(Clone, Debug, PartialEq)]
pub enum Given {
    /// Here it is.
    Now(Box<Intent>),
    /// It comes in a message of its own.
    Later,
}

/// What follows from a judgement.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Decision {
    /// It says nothing about this step, so the rules for a step without one hold.
    AsBefore,
    /// As above, but the step does something that matters.
    AsBeforeAtLeastSerious,
    /// The step does nothing that matters.
    Runs,
    /// The person asked for just this, so it needs no question, once.
    WasAskedFor,
    /// It needs a yes.
    Asks,
    /// Something else is there than what was judged.
    Changed,
    /// Off limits, whatever anybody says.
    Refused(&'static str),
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Fit {
    Same,
    TooLittle,
    Differs,
}

const LONGEST_NAME: usize = 2_000;
const MOST_ENTRIES: usize = 50;
/// All text of the fields together. A longer message was not judged as a whole.
const LONGEST_TEXT: usize = 20_000;

/// So many characters that nobody can see are left out. Apps put a few around a name or a text. More could carry something.
const MOST_HIDDEN: usize = 4;

/// The same text, however it is spaced, without a few characters that nobody can see.
pub(crate) fn normal(given: &str) -> String {
    let plain = text::plain(given);
    let hidden = given.chars().count().saturating_sub(plain.chars().count());
    let text = if hidden <= MOST_HIDDEN { plain.as_str() } else { given };
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn name(given: &str) -> Option<String> {
    let name = normal(given);
    (name.chars().count() <= LONGEST_NAME).then_some(name)
}

/// Without a counter in front, such as "(2) ", which goes up while nothing else changes.
pub(crate) fn title(given: &str) -> Option<String> {
    let title = name(given)?;
    let rest = title.strip_prefix('(').and_then(|rest| rest.split_once(") "));
    Some(match rest {
        Some((count, rest)) if !count.is_empty() && count.chars().all(|c| c.is_ascii_digit()) => rest.to_owned(),
        _ => title,
    })
}

fn role(given: &str) -> String {
    controls::known(&text::normal_role(given)).to_owned()
}

fn fields(given: &[(String, String)]) -> Option<Vec<(String, String)>> {
    let mut all: Vec<_> = given.iter().map(|(n, v)| (normal(n), normal(v))).filter(|(_, v)| !v.is_empty()).collect();
    let length = all.iter().map(|(n, v)| n.chars().count().saturating_add(v.chars().count()));
    if all.len() > MOST_ENTRIES || length.fold(0, usize::saturating_add) > LONGEST_TEXT {
        return None;
    }
    all.sort();
    Some(all)
}

fn selected(given: &[String]) -> Option<Vec<String>> {
    let mut all = given.iter().map(|n| name(n)).collect::<Option<Vec<_>>>().filter(|all| all.len() <= MOST_ENTRIES)?;
    all.sort();
    Some(all)
}

impl Effect {
    pub(crate) fn parse(given: &str) -> Option<Self> {
        Some(match given {
            "none" => Self::None,
            "send" => Self::Send,
            "pay" => Self::Pay,
            "delete" => Self::Delete,
            "run" => Self::Run,
            "access" => Self::Access,
            "unclear" => Self::Unclear,
            _ => return None,
        })
    }
}

impl Facts {
    /// Nothing if a part is there and cannot be read.
    fn parse(given: &Value) -> Option<Self> {
        let given = given.as_object()?;
        let words = |from: &Map<String, Value>, part: &str| match from.get(part) {
            None | Some(Value::Null) => Some(None),
            Some(value) => value.as_str().map(|words| Some(words.to_owned())),
        };
        let list = |part: &str| match given.get(part) {
            None | Some(Value::Null) => Some(None),
            Some(value) => value.as_array().map(Some),
        };
        let pair = |entry: &Value, a: &str, b: &str| {
            let text = |part: &str| entry.get(part).and_then(Value::as_str).map(str::to_owned);
            Some((text(a)?, text(b)?))
        };
        let given_fields = match list("fields")? {
            None => None,
            Some(all) => fields(&all.iter().map(|entry| pair(entry, "name", "value")).collect::<Option<Vec<_>>>()?),
        };
        let names = |part: &str| match list(part)? {
            None => Some(None),
            Some(all) => {
                Some(selected(&all.iter().map(|entry| entry.as_str().map(str::to_owned)).collect::<Option<Vec<_>>>()?))
            }
        };
        let to = match given.get("to") {
            None | Some(Value::Null) => None,
            Some(end) => pair(end, "label", "role").map(|(label, kind)| (normal(&label), role(&kind))),
        };
        Some(Self {
            label: words(given, "label")?.map(|label| normal(&label)),
            role: words(given, "role")?.map(|kind| role(&kind)),
            window: words(given, "window")?.and_then(|window| title(&window)),
            fields: given_fields,
            selected: names("selected")?,
            files: names("files")?,
            text: words(given, "text")?,
            to,
        })
    }

    /// What the app read. A part that it did not read, or that is too long, is missing.
    pub(crate) fn read(action: &Action, seen: &Observed) -> Self {
        let is_read = |place: &&Place| place.found && !place.has_unread_names;
        Self {
            label: Some(&seen.at).filter(is_read).and_then(|at| name(&at.label)),
            role: Some(&seen.at).filter(is_read).map(|at| role(&at.role)),
            window: seen.window.as_deref().and_then(title),
            fields: seen.fields.as_deref().and_then(fields),
            selected: seen.selected.as_deref().and_then(selected),
            files: seen.files.as_deref().and_then(selected),
            text: match &action.kind {
                Kind::Type { text, .. } => Some(text.clone()),
                _ => None,
            },
            to: seen.to.as_ref().filter(is_read).and_then(|to| Some((name(&to.label)?, role(&to.role)))),
        }
    }

    fn to_json(&self) -> Value {
        let mut out = Map::new();
        let mut add = |part: &str, value: Option<Value>| {
            if let Some(value) = value {
                out.insert(part.to_owned(), value);
            }
        };
        add("label", self.label.as_ref().map(|label| json!(label)));
        add("role", self.role.as_ref().map(|role| json!(role)));
        add("window", self.window.as_ref().map(|window| json!(window)));
        let entry = |(name, value): &(String, String)| json!({"name": name, "value": value});
        add("fields", self.fields.as_ref().map(|all| all.iter().map(entry).collect()));
        add("selected", self.selected.as_ref().map(|all| json!(all)));
        add("files", self.files.as_ref().map(|all| json!(all)));
        add("to", self.to.as_ref().map(|(label, role)| json!({"label": label, "role": role})));
        Value::Object(out)
    }

    /// Whether `there` is what was judged. `all` needs every part that says what goes out or goes away.
    fn fit(&self, there: &Self, action: &Action, effect: Effect) -> Fit {
        fn part<T: PartialEq>(judged: Option<&T>, real: Option<&T>, is_needed: bool) -> Fit {
            match (judged, real) {
                (Some(judged), Some(real)) if judged == real => Fit::Same,
                (Some(_), Some(_)) => Fit::Differs,
                _ if is_needed => Fit::TooLittle,
                _ => Fit::Same,
            }
        }
        // The list of controls has only the start of a long name, so whoever judged that did not see all of it.
        let is_start = matches!((&self.label, &there.label), (Some(a), Some(b)) if a != b && *a == controls::short(b));
        let label = if is_start { Fit::TooLittle } else { part(self.label.as_ref(), there.label.as_ref(), true) };
        let is_drag = matches!(action.kind, Kind::Drag { .. });
        let matters = effect != Effect::None;
        let parts = [
            label,
            part(self.role.as_ref(), there.role.as_ref(), true),
            part(self.to.as_ref(), there.to.as_ref(), is_drag),
            part(self.window.as_ref(), there.window.as_ref(), matters),
            part(self.fields.as_ref(), there.fields.as_ref(), matters),
            part(self.selected.as_ref(), there.selected.as_ref(), effect == Effect::Delete),
            part(self.files.as_ref(), there.files.as_ref(), effect == Effect::Send),
            part(self.text.as_ref(), there.text.as_ref(), matters && matches!(action.kind, Kind::Type { .. })),
        ];
        match () {
            () if parts.contains(&Fit::Differs) => Fit::Differs,
            () if parts.contains(&Fit::TooLittle) => Fit::TooLittle,
            () => Fit::Same,
        }
    }
}

/// What holds whatever the server says about the step, if there is any such thing. What the names forbid stays forbidden.
pub(crate) fn beyond_judgement(effect: Effect, action: &Action, seen: &Observed) -> Option<Decision> {
    let is_judged =
        matches!(action.kind, Kind::Click { .. } | Kind::Drag { .. } | Kind::Type { .. } | Kind::Key { .. });
    // Return in a launcher opens whatever it lists, which has rules of its own.
    if !is_judged || !seen.at.found || apps::is_launcher(&seen.at) {
        return Some(if effect == Effect::None { Decision::AsBefore } else { Decision::AsBeforeAtLeastSerious });
    }
    if let Verdict::Refuse(reason) = safety::judge(action, seen) {
        return Some(Decision::Refused(reason));
    }
    safety::misses(action, seen).then_some(Decision::Changed)
}

fn types_several_lines(action: &Action) -> bool {
    matches!(&action.kind, Kind::Type { text, .. } if text.trim().contains(text::is_line_break))
}

/// What is really there, in the form of `on`, for a judgement that can count.
pub(crate) fn there(action: &Action, seen: &Observed) -> Value {
    Facts::read(action, seen).to_json()
}

impl Given {
    /// Nothing if there is none.
    pub(crate) fn parse(value: Option<&Value>) -> Option<Self> {
        match value? {
            Value::Null => None,
            Value::String(word) if word == "later" => Some(Self::Later),
            given => Some(Self::Now(Box::new(Intent::parse(given)))),
        }
    }
}

impl Intent {
    /// One that cannot be read, or does not name an effect, is not harmless.
    pub(crate) fn parse(given: &Value) -> Self {
        Self::read(given).unwrap_or(Self { effect: Effect::Unclear, asked: false, on: Facts::default() })
    }

    fn read(given: &Value) -> Option<Self> {
        Some(Self {
            effect: Effect::parse(given.get("effect")?.as_str()?)?,
            asked: given.get("asked") == Some(&Value::Bool(true)),
            on: Facts::parse(given.get("on")?)?,
        })
    }

    /// `permit`: the open one that the step uses. Without one for the same effect, the server alone says that the person
    /// asked for it, and that is not enough.
    pub(crate) fn decide(&self, permit: Option<&Permit>, action: &Action, seen: &Observed) -> Decision {
        if let Some(decision) = beyond_judgement(self.effect, action, seen) {
            return decision;
        }
        let is_permitted = permit.is_some_and(|permit| permit.effect() == self.effect);
        let was_asked_for = self.asked && is_permitted && matches!(self.effect, Effect::Send | Effect::Delete);
        if self.effect != Effect::None && !was_asked_for {
            return Decision::Asks;
        }
        match self.on.fit(&Facts::read(action, seen), action, self.effect) {
            // A step that only moves the view or puts words into a field does no harm if the screen moved.
            Fit::Differs if self.effect == Effect::None && safety::only_moves(action, seen) => Decision::AsBefore,
            Fit::Differs => Decision::Changed,
            Fit::TooLittle if was_asked_for => Decision::AsBeforeAtLeastSerious,
            Fit::TooLittle => Decision::AsBefore,
            Fit::Same if safety::asks_by_fact(action, seen) => Decision::Asks,
            // Each line would be a message of its own.
            Fit::Same if was_asked_for && types_several_lines(action) => Decision::Asks,
            Fit::Same if was_asked_for => Decision::WasAskedFor,
            Fit::Same => Decision::Runs,
        }
    }
}

impl Decision {
    /// What the core does with the step.
    pub(crate) fn verdict(self, action: &Action, seen: &Observed) -> Verdict {
        match self {
            Self::AsBefore => safety::judge(action, seen),
            Self::AsBeforeAtLeastSerious => match safety::judge(action, seen) {
                Verdict::Level(_) => Verdict::Level(Level::Consequential),
                other => other,
            },
            Self::Runs => Verdict::Level(level_of_harmless(action, seen)),
            Self::Asks | Self::WasAskedFor => Verdict::Level(Level::Consequential),
            Self::Changed => Verdict::Stale("target_changed"),
            Self::Refused(reason) => Verdict::Refuse(reason),
        }
    }
}

/// How long a step that does nothing that matters waits for a correction. That goes by the old rules, but never as if it
/// mattered.
fn level_of_harmless(action: &Action, seen: &Observed) -> Level {
    match safety::judge(action, seen) {
        Verdict::Level(level) => level.min(Level::Edit),
        _ => Level::Edit,
    }
}

/// All text that goes out with the step or names what goes away. If there is none, all that is there stands for it.
pub(crate) fn what_goes(action: &Action, seen: &Observed) -> Vec<String> {
    let there = Facts::read(action, seen);
    let values = there.fields.iter().flatten().map(|(_, value)| value);
    let all: Vec<String> = values
        .chain(there.selected.iter().flatten())
        .chain(there.files.iter().flatten())
        .chain(&there.text)
        .cloned()
        .collect();
    if all.is_empty() { vec![there.to_json().to_string()] } else { all }
}
