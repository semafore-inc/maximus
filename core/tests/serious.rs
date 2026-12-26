//! The server hears whether a step that ran did something serious, so that it never repeats such a step by itself.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, find, has, merged};
use serde_json::{Value, json};

fn result(effects: &[Value]) -> Value {
    effects.iter().find(|e| e["track"] == "maximus.result").expect("a result")["payload"].clone()
}

/// The step `a` was let through to this control.
fn running(action: Value, seen: Value) -> App {
    let mut app = App::working();
    app.act("a", action);
    let seen = merged(json!({"secure":false,"app":"Notes","window":"Garden","context":[]}), &seen);
    let effects = app.seen("a", "", seen);
    assert!(has(&effects, "perform"), "{effects:?}");
    app
}

fn bold() -> App {
    running(json!({"target":{"label":"Bold","role":"button"}}), json!({"label":"Bold","role":"button"}))
}

fn sending() -> App {
    let mut app = App::working();
    let shown = asking(&mut app);
    let effects = app.answer(&shown, true);
    if find(&effects, "check_target").is_some() {
        let effects = app.seen("a", "Send", json!({"app":"Mail"}));
        assert!(has(&effects, "perform"), "{effects:?}");
    }
    app
}

#[test]
fn every_step_that_ran_or_may_have_run_says_whether_it_was_serious() {
    for (serious, start) in [(false, bold as fn() -> App), (true, sending)] {
        let done = result(&start().done("a"));
        assert_eq!((done["status"].as_str(), done["serious"].as_bool()), (Some("done"), Some(serious)));
        let ended =
            |more: Value| result(&start().send(merged(json!({"event":"performed","id":"a","ok":false}), &more)));
        for (more, status) in [(json!({"reason":"gone"}), "failed"), (json!({"partial":true}), "unknown")] {
            let told = ended(more);
            assert_eq!((told["status"].as_str(), told["serious"].as_bool()), (Some(status), Some(serious)));
        }
        let mut app = start();
        let late = app.now + 60_000;
        let told = result(&app.at(late, json!({"event":"tick"})));
        assert_eq!((told["status"].as_str(), told["serious"].as_bool()), (Some("unknown"), Some(serious)));
    }
}

#[test]
fn stop_does_not_hide_it() {
    for (serious, start) in [(false, bold as fn() -> App), (true, sending)] {
        let told = result(&start().send(json!({"event":"stop"})));
        assert_eq!((told["reason"].as_str(), told["serious"].as_bool()), (Some("stopped"), Some(serious)));
    }
}

/// The first answer got lost, and the server sends the step once more.
#[test]
fn a_repeated_answer_says_it_as_well() {
    for (serious, start) in [(false, bold as fn() -> App), (true, sending)] {
        for (ok, status) in [(true, "done"), (false, "failed")] {
            let mut app = start();
            app.send(json!({"event":"performed","id":"a","ok":ok}));
            let told = result(&app.act("a", json!({})));
            assert_eq!((told["reason"].as_str(), told["status"].as_str()), (Some("already_ended"), Some(status)));
            assert_eq!(told["serious"].as_bool(), Some(serious));
        }
    }
}

#[test]
fn a_drawing_is_never_serious() {
    let told = result(&App::working().act("a", json!({"kind":"point"})));
    assert_eq!((told["status"].as_str(), told["serious"].as_bool()), (Some("done"), Some(false)));
}

#[test]
fn a_step_that_failed_before_it_began_did_nothing_serious() {
    let mut app = App::working();
    app.act("a", json!({"kind":"open_app","app":"Garden"}));
    let told =
        result(&app.send(json!({"event":"target_checked","id":"a","check":app.check,"found":false,"element":""})));
    assert_eq!((told["status"].as_str(), told["serious"].as_bool()), (Some("failed"), Some(false)));
}

/// Such a step did nothing, or never began.
#[test]
fn a_step_that_did_not_run_does_not_say_it() {
    let mut app = App::working();
    app.act("a", json!({"target":{"label":"Voice","role":"button"}}));
    let told = result(&app.seen("a", "Bold", json!({"role":"button"})));
    assert_eq!((told["status"].as_str(), &told["serious"]), (Some("stale"), &Value::Null));
    let mut app = App::working();
    let shown = asking(&mut app);
    let told = result(&app.answer(&shown, false));
    assert_eq!((told["status"].as_str(), &told["serious"]), (Some("denied"), &Value::Null));
}
