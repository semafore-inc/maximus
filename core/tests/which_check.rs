//! A step that is turned back says which check it was.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged};
use serde_json::{Value, json};

fn told(label: &str, role: &str, seen: Value) -> Value {
    let mut app = App::working();
    app.act("a", json!({"target":{"label":label,"role":role}}));
    let seen = merged(json!({"secure":false,"app":"Safari","bundle":"com.apple.Safari","window":"Garden"}), &seen);
    let mut effects = app.seen("a", "", seen);
    if has(&effects, "perform") {
        effects = app.done("a");
    }
    effects.iter().find(|e| e["track"] == "maximus.result").unwrap()["payload"].clone()
}

#[test]
fn a_step_that_was_turned_back_says_which_check_it_was() {
    let dock = json!({"label":"","role":"list","app":"Dock","bundle":"com.apple.dock"});
    let told = told("Notes", "dock item", dock);
    assert_eq!((told["reason"].as_str(), told["check"].as_str()), (Some("target_changed"), Some("beside")));
}

#[test]
fn text_that_would_go_onto_a_button_says_so() {
    let mut app = App::working();
    app.act("a", json!({"kind":"type","text":"Hi","target":{"label":"Note","role":"text field"}}));
    let effects = app.seen("a", "Bold", json!({}));
    let told = &effects.iter().find(|e| e["track"] == "maximus.result").unwrap()["payload"];
    assert_eq!((told["reason"].as_str(), told["check"].as_str()), (Some("target_changed"), Some("no_text")));
    assert_eq!(told["target"], json!({"label":"Bold","role":"button"}));
}

#[test]
fn a_step_that_ran_or_was_refused_names_no_check() {
    let ran = told("Voice", "button", json!({"label":"Voice","role":"button"}));
    assert_eq!((ran["status"].as_str(), &ran["check"]), (Some("done"), &Value::Null));
    let closed = told("Code", "field", json!({"label":"Code","role":"text field","secure":true}));
    assert_eq!((closed["reason"].as_str(), &closed["check"]), (Some("secure_field"), &Value::Null));
}
