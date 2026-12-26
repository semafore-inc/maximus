//! Runs every shared fixture in `contract/fixtures`.

use std::path::Path;

use maximus_core::Core;
use serde_json::{Value, json};

/// Every effect the contract names. A misspelt one in `never` would otherwise never be found.
const EFFECTS: [&str; 14] = [
    "check_target",
    "perform",
    "draw",
    "clear",
    "release_all",
    "approval_show",
    "approval_hide",
    "bar",
    "capture",
    "send",
    "wake",
    "epoch",
    "keep",
    "keep_undo",
];

/// The core's latest answers, for the placeholders in a fixture.
#[derive(Default)]
struct Latest {
    approval: Value,
    digest: Value,
    check: Value,
}

impl Latest {
    fn learn(&mut self, effects: &[Value]) {
        for effect in effects {
            match effect["effect"].as_str() {
                Some("approval_show") => {
                    (self.approval, self.digest) = (effect["approval"].clone(), effect["digest"].clone());
                }
                Some("check_target") => self.check = effect["check"].clone(),
                _ => {}
            }
        }
    }

    /// The event with its placeholders filled in.
    fn fill(&self, event: &Value) -> Value {
        let mut event = event.clone();
        for (name, value) in [("approval", &self.approval), ("digest", &self.digest), ("check", &self.check)] {
            if event.get(name) == Some(&json!(format!("${name}"))) {
                event[name] = value.clone();
            }
        }
        event
    }
}

/// True when everything in `wanted` is in `found`. Objects may hold more, lists may not.
fn contains(found: &Value, wanted: &Value) -> bool {
    match (found, wanted) {
        (Value::Object(found), Value::Object(wanted)) => {
            wanted.iter().all(|(name, value)| found.get(name).is_some_and(|f| contains(f, value)))
        }
        (Value::Array(found), Value::Array(wanted)) => {
            found.len() == wanted.len() && found.iter().zip(wanted).all(|(f, w)| contains(f, w))
        }
        // 500 and 500.0 are the same number.
        (Value::Number(f), Value::Number(w)) => f == w || f.as_f64() == w.as_f64(),
        _ => found == wanted,
    }
}

/// An entry of `expect` or `never`: a name, or an object that must be contained in the effect.
fn matches(effect: &Value, entry: &Value) -> bool {
    match entry {
        Value::String(name) => effect["effect"] == **name,
        _ => contains(effect, entry),
    }
}

fn entries<'a>(place: &str, step: &'a Value, list: &str) -> Vec<&'a Value> {
    let entries: Vec<&Value> = step.get(list).and_then(Value::as_array).into_iter().flatten().collect();
    for entry in &entries {
        let name = entry.as_str().or(entry["effect"].as_str()).unwrap_or_default();
        assert!(EFFECTS.contains(&name), "{place}: no such effect: {entry}");
        let vague = list == "expect" && entry.is_string() && ["send", "capture", "perform"].contains(&name);
        assert!(!vague, "{place}: say which {name} is expected");
    }
    entries
}

fn run(name: &str, fixture: &Value) {
    let mut core = Core::new(&fixture.get("settings").unwrap_or(&json!({})).to_string());
    let mut latest = Latest::default();
    for (number, step) in fixture["steps"].as_array().unwrap().iter().enumerate() {
        let place = format!("{name}, step {number}");
        let event = latest.fill(&step["in"]);
        let effects = core.handle(&event.to_string(), step["at"].as_u64().unwrap());
        let effects: Vec<Value> = serde_json::from_str(&effects).unwrap();
        let mut rest = effects.iter();
        for wanted in entries(&place, step, "expect") {
            let found = rest.any(|e| matches(e, wanted));
            assert!(found, "{place}: expected {wanted} in this order, got {effects:#?}");
        }
        for banned in entries(&place, step, "never") {
            let found = effects.iter().any(|e| matches(e, banned));
            assert!(!found, "{place}: {banned} must not happen, got {effects:#?}");
        }
        for (id, status) in step.get("results").and_then(Value::as_object).into_iter().flatten() {
            let sent = effects.iter().any(|e| e["payload"]["id"] == **id && e["payload"]["status"] == *status);
            assert!(sent, "{place}: expected {id} to end as {status}, got {effects:#?}");
        }
        latest.learn(&effects);
    }
}

#[test]
fn entries_match_by_content() {
    let sent = json!({"effect":"send","track":"maximus.control","payload":{"v":1,"event":"asked","ask":2}});
    for entry in [
        json!("send"),
        json!({"effect":"send"}),
        json!({"effect":"send","payload":{"ask":2}}),
        json!({"effect":"send","payload":{"ask":2.0}}),
    ] {
        assert!(matches(&sent, &entry), "{entry}");
    }
    for entry in [
        json!("capture"),
        json!({"effect":"send","payload":{"ask":3}}),
        json!({"effect":"send","payload":{"ask":"2"}}),
        json!({"effect":"send","payload":{"ask":2,"text":null}}),
        json!({"effect":"send","payload":[]}),
    ] {
        assert!(!matches(&sent, &entry), "{entry}");
    }
    let listed = json!({"waiting":["a","b"]});
    assert!(contains(&listed, &json!({"waiting":["a","b"]})));
    for list in [json!([]), json!(["a"]), json!(["b", "a"])] {
        assert!(!contains(&listed, &json!({ "waiting": list })), "{list}");
    }
}

#[test]
fn every_shared_fixture_holds() {
    let folder = Path::new(env!("CARGO_MANIFEST_DIR")).join("../contract/fixtures");
    let mut count = 0;
    for entry in std::fs::read_dir(folder).unwrap() {
        let path = entry.unwrap().path();
        if path.extension().is_some_and(|e| e == "json") {
            let text = std::fs::read_to_string(&path).unwrap();
            run(&path.file_name().unwrap().to_string_lossy(), &serde_json::from_str(&text).unwrap());
            count += 1;
        }
    }
    assert!(count >= 75, "only {count} fixtures were found");
}
