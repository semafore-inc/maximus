//! Text goes into the field that was meant, or nowhere. The result says what was there instead.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged};
use serde_json::{Value, json};

/// The server says that it knows `field_unknown`.
fn knowing() -> App {
    let mut app = App::working();
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true,"field_unknown":true}}));
    app
}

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
    let mut app = knowing();
    assert_eq!(step(&mut app, "a", &type_into("Message"), &subject), (MOVED.into(), was_there.clone()));
    // Also after a click on another one, or on this one for another purpose.
    assert_eq!(step(&mut app, "b", &click("Message"), &field("two", "Body")).0, "run");
    assert_eq!(step(&mut app, "c", &type_into("Message"), &subject), (MOVED.into(), was_there.clone()));
    assert_eq!(step(&mut app, "d", &click("Topic"), &subject).0, "run");
    assert_eq!(step(&mut app, "e", &type_into("Message"), &subject), (MOVED.into(), was_there));
    // With its real name it runs, and so does a field without a name.
    assert_eq!(step(&mut app, "f", &type_into("Subject"), &subject).0, "run");
}

/// The result of a step that ran.
fn ran(app: &mut App, id: &str, action: &Value, seen: &Value) -> Value {
    app.act(id, action.clone());
    assert!(has(&app.seen(id, "", seen.clone()), "perform"), "{action} {seen}");
    app.done(id).iter().find(|e| e["track"] == "maximus.result").expect("a result")["payload"].clone()
}

#[test]
fn a_place_that_says_nothing_about_itself_gets_the_text_and_the_result_says_so() {
    for role in ["text field", "text area", "group", "web area", "hologram"] {
        let place = json!({"element":"one","role":role,"app":"WhatsApp"});
        let result = ran(&mut knowing(), "a", &type_into("Message"), &place);
        assert_eq!((&result["field_unknown"], &result["target"]["label"]), (&json!(true), &json!("")), "{role}");
    }
    // It may hide what is typed.
    for place in [
        json!({"element":"one","role":"group","secure":null}),
        json!({"element":"one","role":"text field","secure":true}),
    ] {
        assert_eq!(step(&mut knowing(), "a", &type_into("Message"), &place).0, "secure_field");
    }
    // Nothing is unknown if the name fits, if it was clicked, or if no field was named.
    let known = |action: Value, place: Value| ran(&mut knowing(), "a", &action, &place)["field_unknown"].is_null();
    assert!(known(type_into("Subject"), field("one", "Subject")));
    assert!(known(json!({"kind":"type","text":"12*7","target":{}}), field("one", "Subject")));
    assert!(known(
        json!({"kind":"type","text":"12*7","target":{"label":"Keypad","role":"group"}}),
        json!({"role":"group"})
    ));
    let mut app = knowing();
    ran(&mut app, "a", &click("Message"), &field("one", ""));
    assert_eq!(ran(&mut app, "b", &type_into("Message"), &field("one", ""))["field_unknown"], Value::Null);
}

/// Some apps tell of one control under a click, and of another one that has the keyboard.
#[test]
fn a_click_and_the_keyboard_may_have_different_controls() {
    let (shell, inner) = (field("shell", ""), field("inner", "Compose"));
    let after = |clicked: &Value, between: &dyn Fn(&mut App), said: &str, there: &Value| {
        let mut app = knowing();
        assert_eq!(step(&mut app, "a", &click("Message"), clicked).0, "run");
        between(&mut app);
        step(&mut app, "b", &type_into(said), there).0
    };
    let nothing = |_: &mut App| {};
    let mut app = knowing();
    ran(&mut app, "a", &click("Message"), &shell);
    for id in ["b", "c"] {
        assert_eq!(ran(&mut app, id, &type_into("Message"), &inner)["field_unknown"], json!(true), "{id}");
    }
    let clears = |app: &mut App| {
        ran(app, "k", &keys(&["cmd", "a"]), &inner);
        ran(app, "l", &keys(&["delete"]), &inner);
    };
    assert_eq!(after(&shell, &clears, "Message", &inner), "run");

    assert_eq!(after(&field("shell", "Compose"), &nothing, "Message", &inner), "run", "both have the same name");

    // These are clearly another field.
    assert_eq!(after(&shell, &nothing, "Subject", &inner), MOVED, "clicked for something else");
    assert_eq!(after(&field("shell", "Message"), &nothing, "Message", &inner), MOVED, "it has left the field");
    assert_eq!(after(&field("two", "Body"), &nothing, "Message", &inner), MOVED, "both have a name");
    assert_eq!(
        after(&shell, &nothing, "Message", &merged(inner.clone(), &json!({"app":"Mail"}))),
        MOVED,
        "another app"
    );
    let tab = |app: &mut App| {
        ran(app, "t", &keys(&["tab"]), &inner);
    };
    assert_eq!(after(&shell, &tab, "Message", &field("next", "Subject")), MOVED, "a key moved it");
    let person = |app: &mut App| {
        app.event("user_input");
        app.now += 2_000;
    };
    assert_eq!(after(&shell, &person, "Message", &inner), MOVED, "the person did something");
}

/// The name that shows is often not the one that the app gives.
#[test]
fn a_field_that_was_clicked_may_have_another_name() {
    let bar = field("one", "smart search field");
    let mut app = knowing();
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
        let mut app = knowing();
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
        step(&mut knowing(), "a", &action, &json!({"role":role,"label":label,"app":"Safari"})).0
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
    let mut app = knowing();
    app.send(json!({"event":"frame","frame":10,"display":1,"app":"com.apple.Safari"}));
    let notes = json!({"front":"com.apple.Notes","bundle":"com.apple.Notes","label":"Title","role":"text field"});
    let action = merged(type_into("Title"), &json!({"frame":10}));
    assert_eq!(
        step(&mut app, "a", &action, &notes),
        ("other_app".into(), json!({"label":"Title","role":"text field"}))
    );
}

/// Return in the same answer as the text: nobody has seen yet where the text went.
#[test]
fn a_key_waits_for_a_picture_of_text_in_an_unknown_field() {
    let picture = |app: &mut App, frame: u64| {
        app.send(json!({"event":"frame","frame":frame,"display":1}));
    };
    let on = |frame: u64, action: Value| merged(action, &json!({ "frame": frame }));
    let (nameless, named) = (field("one", ""), field("one", "Search"));
    for chord in [&["return"][..], &["tab"], &["cmd", "s"]] {
        let mut app = knowing();
        picture(&mut app, 10);
        app.act("a", on(10, type_into("Search")));
        app.act("b", on(10, keys(chord)));
        app.act("c", on(10, json!({"kind":"scroll","dy":3})));
        assert!(has(&app.seen("a", "", nameless.clone()), "perform"));
        app.done("a");
        let effects = app.seen("b", "", merged(nameless.clone(), &json!({"value":"Hi there"})));
        let ends = common::results(&effects);
        assert_eq!(ends[0], common::ended("b", "stale", "field_unknown"), "{chord:?}");
        assert_eq!(ends[1].1, "cancelled", "what comes after it was planned with it");
        // Still the same picture, and then a later one.
        assert_eq!(step(&mut app, "d", &on(10, keys(&["cmd", "s"])), &nameless).0, "field_unknown");
        picture(&mut app, 11);
        assert_eq!(step(&mut app, "e", &on(11, keys(&["cmd", "s"])), &nameless).0, "run");
    }
    // The screen has not changed, so there is no later picture.
    for (wait, ends) in [(2_900, "field_unknown"), (3_000, "run")] {
        let mut app = knowing();
        picture(&mut app, 10);
        ran(&mut app, "a", &on(10, type_into("Search")), &nameless);
        app.now += wait;
        assert_eq!(step(&mut app, "b", &on(10, keys(&["cmd", "s"])), &nameless).0, ends, "{wait}");
    }
    // Nothing waits if the field is known.
    let mut app = knowing();
    picture(&mut app, 10);
    assert_eq!(step(&mut app, "a", &on(10, type_into("Search")), &named).0, "run");
    assert_eq!(step(&mut app, "b", &on(10, keys(&["cmd", "s"])), &named).0, "run");
    // Without a picture, what came before the text had ended is too early.
    let mut app = knowing();
    app.act("a", type_into("Search"));
    app.act("b", keys(&["cmd", "s"]));
    app.seen("a", "", nameless.clone());
    app.done("a");
    assert_eq!(common::results(&app.seen("b", "", nameless.clone())), [common::ended("b", "stale", "field_unknown")]);
    assert_eq!(step(&mut app, "c", &keys(&["cmd", "s"]), &nameless).0, "run");
}

/// An older server would take it that the text went nowhere, and type it a second time.
#[test]
fn a_server_that_does_not_know_field_unknown_never_meets_it() {
    let place = |role: &str| json!({"element":"one","role":role,"app":"WhatsApp"});
    let ready =
        |known: Value| json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true,"field_unknown":known}});
    let mut servers = vec![App::working()];
    for known in [json!(false), json!(null), json!("true"), json!(1)] {
        let mut app = App::working();
        app.send(ready(known));
        servers.push(app);
    }
    // What the last server knew says nothing about the next one.
    let mut app = knowing();
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"connection","up":true}));
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true}}));
    app.send(json!({"event":"frame","frame":1,"display":1}));
    app.task(1, 1, "working");
    servers.push(app);
    for mut app in servers {
        for (id, role) in [("a", "group"), ("b", "hologram")] {
            assert_eq!(step(&mut app, id, &type_into("Message"), &place(role)).0, MOVED, "{role}");
        }
        for (id, role) in [("c", "text field"), ("d", "web area")] {
            assert_eq!(ran(&mut app, id, &type_into("Message"), &place(role))["field_unknown"], Value::Null, "{role}");
        }
        // It can't switch this off by saying nothing.
        assert_eq!(step(&mut app, "f", &type_into("Message"), &field("two", "Subject")).0, MOVED);
        assert_eq!(
            step(&mut app, "g", &type_into("Message"), &merged(place("button"), &json!({"label":"Go"}))).0,
            MOVED
        );
        assert_eq!(step(&mut app, "e", &keys(&["cmd", "s"]), &place("text field")).0, "run", "no key waits");
    }
}
