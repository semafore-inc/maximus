//! Text goes into the field that was meant, or nowhere. The result says what was there instead.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged};
use serde_json::{Value, json};

/// `run`, or the reason of the result and what it says was there.
fn step(app: &mut App, id: &str, action: &Value, seen: &Value) -> (String, Value) {
    app.act(id, action.clone());
    let effects = app.seen(id, "", seen.clone());
    if has(&effects, "perform") {
        app.done(id);
        return ("run".into(), Value::Null);
    }
    let result = &effects.iter().find(|e| e["track"] == "maximus.result").expect("a result")["payload"];
    (result["reason"].as_str().unwrap().into(), result["target"].clone())
}

fn type_into(label: &str) -> Value {
    json!({"kind":"type","text":"Hi there","target":{"label":label,"role":"text field"}})
}

fn click(label: &str) -> Value {
    json!({"target":{"label":label,"role":"text field"}})
}

fn keys(keys: &[&str]) -> Value {
    json!({"kind":"key","keys":keys})
}

fn field(element: &str, label: &str) -> Value {
    json!({"element":element,"label":label,"role":"text field","app":"Safari"})
}

const MOVED: &str = "target_changed";

#[test]
fn text_does_not_go_into_another_field() {
    let subject = merged(field("one", "Subject"), &json!({"x":400,"y":205}));
    let was_there = json!({"label":"Subject","role":"text field","x":400,"y":205});
    let mut app = App::working();
    assert_eq!(step(&mut app, "a", &type_into("Message"), &subject), (MOVED.into(), was_there.clone()));
    // Also after a click on another one, or on this one for another purpose.
    assert_eq!(step(&mut app, "b", &click("Message"), &field("two", "Body")).0, "run");
    assert_eq!(step(&mut app, "c", &type_into("Message"), &subject), (MOVED.into(), was_there.clone()));
    assert_eq!(step(&mut app, "d", &click("Topic"), &subject).0, "run");
    assert_eq!(step(&mut app, "e", &type_into("Message"), &subject), (MOVED.into(), was_there));
    // With its real name it runs, and so does a field without a name.
    assert_eq!(step(&mut app, "f", &type_into("Subject"), &subject).0, "run");
    assert_eq!(step(&mut app, "g", &type_into("Message"), &field("two", "")).0, "run");
}

/// The name that shows is often not the one that the app gives.
#[test]
fn a_field_that_was_clicked_may_have_another_name() {
    let bar = field("one", "smart search field");
    let mut app = App::working();
    assert_eq!(step(&mut app, "a", &click("Search or enter website name"), &bar).0, "run");
    assert_eq!(step(&mut app, "b", &keys(&["cmd", "a"]), &bar).0, "run");
    assert_eq!(step(&mut app, "c", &type_into("Search or enter website name"), &bar).0, "run");
    assert_eq!(step(&mut app, "d", &type_into("Search or enter website name"), &bar).0, "run");
    let twin = field("two", "smart search field");
    assert_eq!(step(&mut app, "e", &type_into("Search or enter website name"), &twin).0, MOVED);
}

#[test]
fn a_shortcut_goes_to_the_field_that_was_meant() {
    let page = json!({"element":"page","label":"News","role":"web area","app":"Safari"});
    let bar = field("one", "smart search field");
    let after = |chord: &[&str], before: &Value, between: &dyn Fn(&mut App)| {
        let mut app = App::working();
        assert_eq!(step(&mut app, "a", &keys(chord), before).0, "run");
        between(&mut app);
        step(&mut app, "b", &type_into("Search or enter website name"), &bar).0
    };
    let nothing = |_: &mut App| {};
    assert_eq!(after(&["cmd", "l"], &page, &nothing), "run");
    // It did not move the keyboard, so nobody knows whether this is the one.
    assert_eq!(after(&["cmd", "a"], &bar, &nothing), MOVED);
    // Tab goes to whatever is next.
    assert_eq!(after(&["tab"], &page, &nothing), MOVED);
    let person = |app: &mut App| {
        app.event("user_input");
        app.now += 2_000;
    };
    assert_eq!(after(&["cmd", "l"], &page, &person), MOVED);
    let scrolls = |app: &mut App| assert_eq!(step(app, "s", &json!({"kind":"scroll","dy":3}), &page).0, "run");
    assert_eq!(after(&["cmd", "l"], &page, &scrolls), MOVED);
}

#[test]
fn text_goes_nowhere_but_into_something_that_takes_it() {
    let onto = |said: Value, role: &str, label: &str| {
        let action = json!({"kind":"type","text":"Hi there","target":said});
        step(&mut App::working(), "a", &action, &json!({"role":role,"label":label,"app":"Safari"})).0
    };
    // A space presses what has the keyboard.
    for role in ["button", "link", "check box", "pop up button", "tab", "row", "static text", "slider", "image"] {
        for said in [json!({}), json!({"label":"Next","role":role}), json!({"label":"Next","role":"text field"})] {
            assert_eq!(onto(said.clone(), role, "Next"), MOVED, "{said} {role}");
        }
    }
    // These may take it without saying so.
    for role in ["web area", "canvas", "scroll area"] {
        assert_eq!(onto(json!({"label":"Document","role":"text area"}), role, ""), "run", "{role}");
    }
    for role in ["web area", "canvas", "scroll area", "group", "window", "hologram"] {
        assert_eq!(onto(json!({"label":"Keypad","role":"group"}), role, "Keypad"), "run", "{role}");
        assert_eq!(onto(json!({"label":"Message","role":"text field"}), role, "Keypad"), MOVED, "{role}");
    }
}

#[test]
fn a_step_for_another_app_says_what_is_in_front() {
    let mut app = App::working();
    app.send(json!({"event":"frame","frame":10,"display":1,"app":"com.apple.Safari"}));
    let notes = json!({"front":"com.apple.Notes","bundle":"com.apple.Notes","label":"Title","role":"text field"});
    let action = merged(type_into("Title"), &json!({"frame":10}));
    assert_eq!(
        step(&mut app, "a", &action, &notes),
        ("other_app".into(), json!({"label":"Title","role":"text field"}))
    );
}
