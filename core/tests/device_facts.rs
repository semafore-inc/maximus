//! Device observations cross the core without field contents.
#![allow(clippy::arithmetic_side_effects)]

mod common;
use common::{App, has};
use serde_json::{Value, json};

#[test]
fn only_numeric_observations_of_successful_steps_reach_the_server() {
    for ok in [true, false] {
        let mut app = App::working();
        app.act("a", json!({"kind":"type", "text":"Agenda"}));
        assert!(has(&app.seen("a", "Title", json!({"role":"text field"})), "perform"));
        let effects = app.send(json!({"event":"performed", "id":"a", "ok":ok,
            "now":{"text":[0,1], "changed":true, "state":["off","on"], "scrolled":true, "value":"private text", "front":"bad"}}));
        let result = effects.iter().find(|e| e["track"] == "maximus.result").unwrap();
        assert_eq!(
            result["payload"]["now"],
            if ok { json!({"text":[0,1], "changed":true, "state":["off","on"], "scrolled":true}) } else { Value::Null }
        );
    }
}

#[test]
fn malformed_counts_and_late_observations_prove_nothing() {
    let mut app = App::working();
    app.act("a", json!({"kind":"type", "text":"Agenda"}));
    app.seen("a", "Title", json!({"role":"text field"}));
    let effects = app.send(json!({"event":"performed", "id":"a", "ok":true, "now":{"text":[-1,"secret"]}}));
    let result = effects.iter().find(|e| e["track"] == "maximus.result").unwrap();
    assert!(result["payload"]["now"].is_null());
    let late = app.send(json!({"event":"performed", "id":"a", "ok":true,"now":{"text":[0,1]}}));
    assert!(!late.iter().any(|e| e["track"] == "maximus.result"));
}

#[test]
fn an_interrupted_step_cannot_prove_a_text_was_entered() {
    let mut app = App::working();
    app.act("a", json!({"kind":"type", "text":"Agenda"}));
    app.seen("a", "Title", json!({"role":"text field"}));
    let effects = app.send(json!({"event":"performed", "id":"a", "ok":true, "partial":true, "now":{"text":[0,1]}}));
    let result = effects.iter().find(|e| e["track"] == "maximus.result").unwrap();
    assert_eq!(result["payload"]["status"], "unknown");
    assert!(result["payload"]["now"].is_null());
}
