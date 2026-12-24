//! Runs every shared fixture in `contract/fixtures`.
#![allow(clippy::arithmetic_side_effects)]

use std::path::Path;

use maximus_core::Core;
use serde_json::{Value, json};

fn run(name: &str, fixture: &Value) {
    let mut core = Core::new(&fixture.get("settings").unwrap_or(&json!({})).to_string());
    for (number, step) in fixture["steps"].as_array().unwrap().iter().enumerate() {
        let effects = core.handle(&step["in"].to_string(), step["at"].as_u64().unwrap());
        let effects: Vec<Value> = serde_json::from_str(&effects).unwrap();
        let has = |wanted: &Value| effects.iter().any(|e| e["effect"] == *wanted);
        for wanted in step.get("expect").and_then(Value::as_array).into_iter().flatten() {
            assert!(has(wanted), "{name}, step {number}: expected {wanted}, got {effects:#?}");
        }
        for banned in step.get("never").and_then(Value::as_array).into_iter().flatten() {
            assert!(!has(banned), "{name}, step {number}: {banned} must not happen, got {effects:#?}");
        }
        for (track, status) in step.get("results").and_then(Value::as_object).into_iter().flatten() {
            let sent = effects.iter().any(|e| e["payload"]["id"] == **track && e["payload"]["status"] == *status);
            assert!(sent, "{name}, step {number}: expected {track} to end as {status}, got {effects:#?}");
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
    assert!(count >= 5, "only {count} fixtures were found");
}
