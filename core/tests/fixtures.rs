//! Runs every shared fixture in `contract/fixtures`.

use std::path::Path;

use maximus_core::Core;
use serde_json::{Value, json};

/// Puts the values of the latest question where the fixture has placeholders.
fn filled(event: &Value, shown: &Value) -> Value {
    let mut event = event.clone();
    for (name, placeholder) in [("approval", "$approval"), ("digest", "$digest")] {
        if event.get(name) == Some(&json!(placeholder)) {
            event[name] = shown[name].clone();
        }
    }
    event
}

fn run(name: &str, fixture: &Value) {
    let mut core = Core::new(&fixture.get("settings").unwrap_or(&json!({})).to_string());
    let mut shown = Value::Null;
    for (number, step) in fixture["steps"].as_array().unwrap().iter().enumerate() {
        let event = filled(&step["in"], &shown);
        let effects = core.handle(&event.to_string(), step["at"].as_u64().unwrap());
        let effects: Vec<Value> = serde_json::from_str(&effects).unwrap();
        let mut rest = effects.iter();
        for wanted in step.get("expect").and_then(Value::as_array).into_iter().flatten() {
            let found = rest.any(|e| e["effect"] == *wanted);
            assert!(found, "{name}, step {number}: expected {wanted} in this order, got {effects:#?}");
        }
        for banned in step.get("never").and_then(Value::as_array).into_iter().flatten() {
            let found = effects.iter().any(|e| e["effect"] == *banned);
            assert!(!found, "{name}, step {number}: {banned} must not happen, got {effects:#?}");
        }
        for (id, status) in step.get("results").and_then(Value::as_object).into_iter().flatten() {
            let sent = effects.iter().any(|e| e["payload"]["id"] == **id && e["payload"]["status"] == *status);
            assert!(sent, "{name}, step {number}: expected {id} to end as {status}, got {effects:#?}");
        }
        if let Some(question) = effects.iter().rfind(|e| e["effect"] == "approval_show") {
            shown = question.clone();
        }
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
    assert!(count >= 24, "only {count} fixtures were found");
}
