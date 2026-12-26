//! A click meant for a text field, on a page that has other parts inside that field or over it.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has, merged, results};
use serde_json::{Value, json};

/// How a step ended or went on, and what the server hears of it.
fn after(action: Value, seen: &Value) -> (String, Value) {
    let mut app = App::working();
    app.act("a", action);
    let label = seen["label"].as_str().unwrap().to_owned();
    let mut effects = app.seen("a", &label, seen.clone());
    let went = if find(&effects, "approval_show").is_some() {
        "asks".to_owned()
    } else if has(&effects, "perform") {
        effects = app.done("a");
        "runs".to_owned()
    } else {
        results(&effects)[0].2.clone()
    };
    let told = effects.iter().find(|e| e["track"] == "maximus.result").map(|e| e["payload"].clone());
    (went, told.unwrap_or_default())
}

fn click(label: &str, role: &str) -> Value {
    json!({"target":{"label":label,"role":role}})
}

fn went(label: &str, role: &str, seen: &Value) -> String {
    after(click(label, role), seen).0
}

fn on_a_page(more: Value) -> Value {
    merged(json!({"secure":false,"app":"Safari","bundle":"com.apple.Safari","window":"Garden"}), &more)
}

fn field() -> Value {
    json!({"found":true,"label":"Message to Priya","names":["Write something"],"role":"text area","secure":false,"app":"Safari",
        "bundle":"com.apple.Safari"})
}

/// A paragraph in the field, which has no name.
fn paragraph() -> Value {
    on_a_page(json!({"label":"","role":"group","text_field":field()}))
}

/// The part of the page that holds the field. Something over the field that Accessibility does not know was hit.
fn part_of_the_page() -> Value {
    on_a_page(json!({"label":"Chat with Priya","role":"group","text_field":field()}))
}

#[test]
fn a_click_for_a_field_runs_on_what_is_in_it_or_over_it() {
    for seen in [paragraph(), part_of_the_page()] {
        for role in ["field", "text field", "text area", "input", "AXTextArea"] {
            let (went, told) = after(click("Write something", role), &seen);
            assert_eq!(went, "runs", "{role}, {seen}");
            assert_eq!(
                told["target"],
                json!({"label":"Message to Priya","role":"text area"}),
                "the server learns its real name"
            );
        }
        // Another word for its kind, but exactly one of its names.
        for label in ["Write something", "write something…", "Message to Priya"] {
            assert_eq!(went(label, "text", &seen), "runs", "{label}");
        }
    }
}

#[test]
fn a_field_that_hides_what_is_typed_stays_closed() {
    for secret in [
        json!({"secure":true}),
        json!({"secure":null}),
        json!({"label":"Password"}),
        json!({"role":"secure text field"}),
    ] {
        for seen in [paragraph(), part_of_the_page()] {
            let seen = merged(seen, &json!({"text_field":merged(field(), &secret)}));
            assert_eq!(went("Write something", "field", &seen), "secure_field", "{secret}");
        }
    }
}

/// The field only helps a click that was meant for it. Whatever else was meant is judged by what is there, as always.
#[test]
fn nothing_else_becomes_a_click_on_the_field() {
    let without = |seen: &Value| merged(seen.clone(), &json!({"text_field":null}));
    for seen in [paragraph(), part_of_the_page()] {
        for (label, role) in
            [("Delete", "button"), ("Send", "button"), ("Search", "button"), ("12:04", "text"), ("Write", "text")]
        {
            let with = after(click(label, role), &seen);
            assert_eq!(with, after(click(label, role), &without(&seen)), "{label}, {seen}");
        }
    }
    assert_eq!(went("Delete", "button", &paragraph()), "asks");
    // The app only looks for a field if a group was hit. If it says more, that changes nothing.
    for (label, role) in [("Send", "button"), ("Garden", "link"), ("Voice", "image")] {
        let seen = on_a_page(json!({"label":label,"role":role,"text_field":field()}));
        let step = || click("Write something", "field");
        assert_eq!(after(step(), &seen), after(step(), &without(&seen)), "{label}");
    }
    // A page can make a button of a group. One that says what it does is judged by that.
    let serious = on_a_page(json!({"label":"Delete","role":"group","text_field":field()}));
    assert_eq!(
        after(click("Write something", "field"), &serious),
        after(click("Write something", "field"), &without(&serious))
    );
    // Text goes where the keyboard is, and not to a place.
    let typed = json!({"kind":"type","text":"Hi","target":{"label":"Write something","role":"field"}});
    assert_eq!(after(typed, &paragraph()).0, "target_changed");
}

#[test]
fn what_is_off_limits_stays_so() {
    let own = merged(paragraph(), &json!({"own":true}));
    assert_eq!(went("Write something", "field", &own), "own_controls");
    let settings = merged(paragraph(), &json!({"bundle":"com.apple.systempreferences","app":"System Settings"}));
    assert_eq!(went("Write something", "field", &settings), "security_settings");
    let secret = merged(paragraph(), &json!({"secure":true}));
    assert_eq!(went("Write something", "field", &secret), "secure_field");
    // The app of the field is the one that was hit, whatever the field says.
    let odd = merged(settings, &json!({"text_field":field()}));
    assert_eq!(went("Write something", "field", &odd), "security_settings");
}

/// Something that cannot be read is no field.
#[test]
fn a_field_that_cannot_be_read_changes_nothing() {
    for odd in [
        json!("a field"),
        json!({}),
        json!([field()]),
        merged(field(), &json!({"found":false})),
        merged(field(), &json!({"role":"button"})),
    ] {
        let seen = merged(paragraph(), &json!({"text_field":odd}));
        assert_eq!(went("Write something", "field", &seen), "target_changed", "{odd}");
    }
}

#[test]
fn a_step_that_was_turned_back_says_which_check_it_was() {
    let check = |label: &str, role: &str, seen: Value| {
        let (went, told) = after(click(label, role), &seen);
        assert_eq!(went, "target_changed");
        told["check"].clone()
    };
    assert_eq!(check("Write something", "field", on_a_page(json!({"label":"","role":"group"}))), "kind");
    assert_eq!(check("Write something", "field", on_a_page(json!({"label":"Voice","role":"button"}))), "name");
    let dock = json!({"label":"","role":"list","secure":false,"app":"Dock","bundle":"com.apple.dock"});
    assert_eq!(check("Notes", "dock item", dock), "beside");
    let (went, told) = after(click("Voice", "button"), &on_a_page(json!({"label":"Voice","role":"button"})));
    assert_eq!((went.as_str(), &told["check"]), ("runs", &Value::Null));
}
