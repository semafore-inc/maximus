//! What a result and an `asked` tell the server beyond how the step ended.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, merged};
use serde_json::{Value, json};

fn picture(app: &mut App, frame: u64, display: u64) {
    app.send(json!({"event":"frame","frame":frame,"display":display}));
}

/// The step `a` is under way, based on picture 5.
fn under_way() -> App {
    let mut app = App::working();
    picture(&mut app, 5, 1);
    app.act("a", json!({"frame":5}));
    assert!(find(&app.seen("a", "Bar", json!({})), "perform").is_some());
    app
}

fn named(effects: &[Value]) -> Value {
    let result = effects.iter().find(|e| e["track"] == "maximus.result").expect("a result");
    result["payload"].get("frame").cloned().unwrap_or(Value::Null)
}

fn performed(app: &mut App, extra: &Value) -> Vec<Value> {
    app.send(merged(json!({"event":"performed","id":"a","ok":true}), extra))
}

#[test]
fn a_result_names_the_picture_that_the_app_gives() {
    for ends in [json!({"ok":true}), json!({"ok":false}), json!({"partial":true})] {
        let mut app = under_way();
        picture(&mut app, 6, 1);
        picture(&mut app, 7, 1);
        assert_eq!(named(&performed(&mut app, &merged(ends, &json!({"frame":6})))), 6);
    }
}

#[test]
fn a_result_never_names_a_picture_that_is_still_to_come() {
    let mut app = under_way();
    picture(&mut app, 7, 1);
    assert_eq!(named(&performed(&mut app, &json!({"frame":8}))), 7);
    // The numbers count over all displays.
    let mut app = under_way();
    picture(&mut app, 9, 2);
    assert_eq!(named(&performed(&mut app, &json!({"frame":8}))), 8);
    // The core knows of no picture at all.
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    assert_eq!(named(&performed(&mut app, &json!({"frame":8}))), Value::Null);
}

#[test]
fn without_a_readable_number_a_result_names_the_newest_picture() {
    for extra in [json!({}), json!({"frame":null}), json!({"frame":-1}), json!({"frame":"6"}), json!({"frame":6.5})] {
        let mut app = under_way();
        picture(&mut app, 7, 1);
        assert_eq!(named(&performed(&mut app, &extra)), 7, "{extra}");
    }
}

#[test]
fn the_number_is_only_for_the_step_that_was_performed() {
    let mut app = under_way();
    app.act("b", json!({"frame":5}));
    picture(&mut app, 7, 1);
    let effects = performed(&mut app, &json!({"ok":false,"frame":6}));
    let frames: Vec<_> = effects.iter().filter(|e| e["track"] == "maximus.result").map(|e| &e["payload"]).collect();
    assert_eq!((&frames[0]["id"], &frames[0]["frame"]), (&json!("a"), &json!(6)));
    assert_eq!((&frames[1]["id"], &frames[1]["frame"]), (&json!("b"), &json!(7)));
    // A step that is not under way gets no result, whatever it names.
    assert!(performed(&mut app, &json!({"frame":6})).iter().all(|e| e["effect"] != "send"));
}

#[test]
fn a_report_that_comes_too_late_changes_nothing() {
    let mut app = under_way();
    picture(&mut app, 7, 1);
    app.now += 600_000;
    let effects = performed(&mut app, &json!({"frame":6}));
    let results: Vec<_> = effects.iter().filter(|e| e["track"] == "maximus.result").collect();
    assert_eq!(results.len(), 1);
    assert_eq!((&results[0]["payload"]["status"], named(&effects)), (&json!("unknown"), json!(7)));
}

fn asked(effects: &[Value]) -> Vec<(u64, String)> {
    let payloads = effects.iter().filter(|e| e["payload"]["event"] == "asked").map(|e| &e["payload"]);
    payloads.map(|p| (p["ask"].as_u64().unwrap(), p["from"].as_str().unwrap_or_default().to_owned())).collect()
}

#[test]
fn asked_says_where_it_came_from_each_time() {
    let mut app = App::new();
    let speech = app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(asked(&speech), [(1, "speech".into())]);
    assert_eq!(asked(&app.event("resume")), [(2, "resume".into())]);
    assert_eq!(asked(&app.typed("and this")), []);
    // Two were lost with the connection, and two were made without one.
    app.send(json!({"event":"connection","up":false}));
    app.event("resume");
    app.send(json!({"event":"speech","state":"started"}));
    let mut again = asked(&app.send(json!({"event":"connection","up":true})));
    again.sort();
    let all = [(1, "speech"), (2, "resume"), (4, "resume"), (5, "speech")];
    assert_eq!(again, all.map(|(ask, from)| (ask, from.to_owned())));
}
