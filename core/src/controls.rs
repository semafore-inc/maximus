//! What the server gets to know about real controls: one by itself, or all that a picture shows. That list is whole or not
//! sent at all.

use serde_json::{Value, json};

use crate::observed::Place;
use crate::safety;
use crate::text::{normal_role, plain};

/// More would not fit into one message of the connection, and a list is never split.
pub(crate) const MAX_BYTES: usize = 15_000;
const MAX_CONTROLS: usize = 200;
const MAX_LABEL: usize = 80;
/// For a role that the core does not know, so that nobody can write something into it.
const OTHER_ROLE: &str = "control";

/// Every control with its own fields only, or nothing if one of them cannot be read or must not be in a list.
pub(crate) fn list(given: &Value) -> Option<Vec<Value>> {
    let given = given.as_array().filter(|all| (1..=MAX_CONTROLS).contains(&all.len()))?;
    given.iter().map(control).collect()
}

fn control(given: &Value) -> Option<Value> {
    let text = |name: &str| given.get(name).and_then(Value::as_str);
    let (label, role) = (text("label")?, normal_role(text("role")?));
    // As for a step: only a control that is said to be open is.
    let is_open = given.get("secure") == Some(&Value::Bool(false));
    if !is_open || safety::is_secret(label, &role) {
        return None;
    }
    Some(
        json!({"label": short(label), "role": known(&role), "x": place(given.get("x")?)?, "y": place(given.get("y")?)?}),
    )
}

/// The real control that a step would have reached, so that the server can name it as its app does.
pub(crate) fn named(at: &Place) -> Value {
    let mut control = json!({"label": short(&at.label), "role": known(&at.role)});
    if let (Some(fields), Some((x, y))) = (control.as_object_mut(), at.middle) {
        fields.extend([("x".to_owned(), json!(x)), ("y".to_owned(), json!(y))]);
    }
    control
}

fn known(role: &str) -> &str {
    if safety::is_known_role(role) { role } else { OTHER_ROLE }
}

/// A whole number of thousandths.
pub(crate) fn place(given: &Value) -> Option<u64> {
    let exact = given.as_f64().filter(|exact| (0.0..=1000.0).contains(exact))?;
    format!("{:.0}", exact.abs()).parse().ok()
}

/// One line with only what can be seen, cut between words if there are any. A click that repeats it fits the real control.
pub(crate) fn short(label: &str) -> String {
    let line = plain(label).split_whitespace().collect::<Vec<_>>().join(" ");
    if line.chars().count() <= MAX_LABEL {
        return line;
    }
    let ends_word = |c: char| !c.is_alphanumeric() && !matches!(c, '\'' | '\u{2019}');
    let start: String = line.chars().take(MAX_LABEL).collect();
    let whole = start.rfind(ends_word).and_then(|end| start.get(..end)).map(str::trim_end).filter(|w| !w.is_empty());
    let cut: String = line.chars().take(MAX_LABEL.saturating_sub(1)).collect();
    format!("{}…", whole.unwrap_or(&cut))
}
