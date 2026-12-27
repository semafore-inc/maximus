//! A yes is for one control. Another one that looks the same, or a window nobody could read, never gets it.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, ended, find, has, results};
use serde_json::{Value, json};

/// "Send" in a mail app, with these fields changed.
fn send(app: &mut App, extra: Value) -> Vec<Value> {
    app.seen("a", "Send", common::merged(json!({"app":"Mail"}), &extra))
}

fn acting(extra: Value) -> App {
    let mut app = App::working();
    assert!(has(&app.act("a", extra), "check_target"));
    app
}

#[test]
fn a_yes_does_not_count_for_another_control_that_looks_the_same() {
    // It takes the place while the question shows. The app notices.
    let mut app = App::working();
    let first = asking(&mut app);
    let effects = send(&mut app, json!({"element":"two"}));
    assert!(has(&effects, "approval_hide") && has(&effects, "check_target"));
    assert!(!has(&app.answer(&first, true), "perform"));
    let second = find(&send(&mut app, json!({"element":"two"})), "approval_show").unwrap().clone();
    assert_ne!(first["digest"], second["digest"]);
    assert_eq!(first["summary"], second["summary"]);

    // It takes the place after the yes.
    assert!(has(&app.answer(&second, true), "check_target"));
    let effects = send(&mut app, json!({"element":"three"}));
    assert!(!has(&effects, "perform"));
    let third = find(&effects, "approval_show").unwrap().clone();
    app.answer(&third, true);
    assert!(has(&send(&mut app, json!({"element":"three"})), "perform"));
}

#[test]
fn a_question_stays_while_its_control_does() {
    let mut app = App::working();
    let shown = asking(&mut app);
    assert!(send(&mut app, json!({})).is_empty());
    app.answer(&shown, true);
    assert!(has(&send(&mut app, json!({})), "perform"));
}

#[test]
fn an_element_that_breaks_the_rules_is_refused() {
    let bad = [Value::Null, json!(""), json!(7), json!(["one"]), json!("x".repeat(65))];
    for element in &bad {
        for label in ["Bar", "Send"] {
            let mut app = acting(json!({}));
            let effects = app.seen("a", label, json!({"element":element}));
            assert_eq!(results(&effects), [ended("a", "refused", "bad_element")], "{label} {element}");
            assert!(!has(&effects, "perform") && !has(&effects, "approval_show"));
        }
        // A broken one after the yes, or while the question shows, is no match either.
        let mut app = App::working();
        let shown = asking(&mut app);
        assert!(has(&send(&mut app, json!({"element":element})), "approval_hide"), "{element}");
        assert_eq!(results(&send(&mut app, json!({"element":element}))), [ended("a", "refused", "bad_element")]);
        assert!(!has(&app.answer(&shown, true), "check_target"));
    }
    // It is counted in characters.
    let mut app = acting(json!({}));
    assert!(has(&app.seen("a", "Bar", json!({"element":"é".repeat(64)})), "perform"));
    // Nothing was found, but it is needed all the same.
    let mut app = acting(json!({}));
    let effects = app.seen("a", "", json!({"found":false,"element":null}));
    assert_eq!(results(&effects), [ended("a", "refused", "bad_element")]);
    let mut app = acting(json!({}));
    let effects = app.seen("a", "", json!({"found":false,"element":""}));
    assert_eq!(results(&effects), [ended("a", "stale", "target_not_found")]);
}

#[test]
fn an_empty_element_cannot_be_approved() {
    let press = |keys: Value, element: &str| {
        let mut app = acting(json!({"kind":"key","keys":keys}));
        app.seen("a", "", json!({"found":false,"role":"","element":element}))
    };
    // Return with no focused control goes to the process in front.
    assert!(has(&press(json!(["return"]), "process 7"), "approval_show"));
    let effects = press(json!(["return"]), "");
    assert_eq!(results(&effects), [ended("a", "refused", "element_unknown")]);
    assert!(!has(&effects, "approval_show"));
    // What needs no yes can still run.
    assert!(has(&press(json!(["cmd", "c"]), ""), "perform"));
}

#[test]
fn both_ends_of_a_drag_are_part_of_the_yes() {
    let drag = json!({"kind":"drag","x":1,"y":1,"x2":9,"y2":9,"target":{}});
    let end = |element: Value| {
        json!({"role":"image","to":
            {"found":true,"element":element,"label":"Trash","role":"dock item","secure":false,"app":"Dock"}})
    };
    let mut app = acting(drag.clone());
    let shown = find(&app.seen("a", "Legend", end(json!("bin"))), "approval_show").unwrap().clone();
    app.answer(&shown, true);
    let effects = app.seen("a", "Legend", end(json!("other bin")));
    assert!(has(&effects, "approval_show") && !has(&effects, "perform"));

    for element in [Value::Null, json!(""), json!("x".repeat(65))] {
        let effects = acting(drag.clone()).seen("a", "Legend", end(element));
        assert_eq!(results(&effects), [ended("a", "refused", "bad_element")]);
    }
    // Nobody can agree to an end that was not read, whatever else is said about it.
    let named = json!({"found":"true","element":"bin","label":"Trash","role":"dock item","secure":false,"app":"Dock"});
    for to in [
        Value::Null,
        json!({"found":false,"element":""}),
        json!({"found":false,"element":"process 7"}),
        json!({"element":"process 7"}),
        named,
    ] {
        let effects = acting(drag.clone()).seen("a", "Legend", json!({"role":"image","to":to}));
        assert_eq!(results(&effects), [ended("a", "refused", "element_unknown")]);
    }
}

#[test]
fn an_app_to_open_has_an_element_as_well() {
    let open = json!({"kind":"open_app","app":"Frobnicate"});
    let mut app = acting(open.clone());
    let shown = find(&app.located("a", "Frobnicate", Value::Null), "approval_show").unwrap().clone();
    app.answer(&shown, true);
    let check = app.check;
    let effects = app.send(json!({"event":"target_checked","id":"a","check":check,"found":true,"element":"a copy",
        "app":"Frobnicate"}));
    assert!(has(&effects, "approval_show") && !has(&effects, "perform"));
}

#[test]
fn a_window_that_was_not_read_to_its_end_can_still_be_agreed_to() {
    let warns = |shown: &Value| shown["details"].to_string().contains("Look at it first.");
    let context = json!([{"name":"To","value":"Mom"}]);
    for incomplete in [json!(true), json!("yes"), json!(1)] {
        for context in [json!([]), context.clone()] {
            let mut app = acting(json!({}));
            let seen = json!({"incomplete":incomplete,"context":context});
            let shown = find(&send(&mut app, seen.clone()), "approval_show").unwrap().clone();
            assert!(warns(&shown), "{shown}");
            app.answer(&shown, true);
            assert!(has(&send(&mut app, seen), "perform"));
        }
    }
    // It turns out while the question shows, or after the yes. That is a new question, with the warning.
    let mut app = App::working();
    let shown = asking(&mut app);
    assert!(has(&send(&mut app, json!({"incomplete":true})), "approval_hide"));
    assert!(!has(&app.answer(&shown, true), "perform"));
    let mut app = App::working();
    let shown = asking(&mut app);
    app.answer(&shown, true);
    let effects = send(&mut app, json!({"incomplete":true}));
    assert!(warns(find(&effects, "approval_show").unwrap()) && !has(&effects, "perform"));
    // What needs no yes runs, and "false" says nothing.
    assert!(has(&acting(json!({})).seen("a", "Bar", json!({"incomplete":true})), "perform"));
    for complete in [json!(false), Value::Null] {
        let seen = json!({"incomplete":complete,"context":context});
        assert!(!warns(find(&send(&mut acting(json!({})), seen), "approval_show").unwrap()));
    }
}

#[test]
fn the_last_look_counts_when_nothing_is_asked() {
    // The edit waits for the person to finish, and the control is read again.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.act("a", json!({"from_partial":true}));
    assert!(!has(&app.seen("a", "Bar", json!({"element":"one"})), "perform"));
    app.send(json!({"event":"speech","state":"ended"}));
    assert!(!has(&app.seen("a", "Bar", json!({"element":"one"})), "perform"));
    app.now += 400;
    assert!(has(&app.event("tick"), "check_target"));
    assert!(has(&app.seen("a", "Bar", json!({"element":"two"})), "perform"));
}

#[test]
fn the_element_goes_nowhere() {
    let secret = json!({"element":"element-4711"});
    let mut app = acting(json!({}));
    let mut all = send(&mut app, secret.clone());
    let shown = find(&all, "approval_show").unwrap().clone();
    all.extend(app.answer(&shown, true));
    all.extend(send(&mut app, secret.clone()));
    all.extend(app.done("a"));
    assert!(has(&all, "perform"));
    app.act("b", json!({}));
    all.extend(app.seen("b", "Password", secret));
    assert!(!format!("{all:?}").contains("4711"));
}
