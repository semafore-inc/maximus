//! What a server hears about the work before, when a connection comes up again.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking};
use serde_json::{Value, json};

const MINUTE: u64 = 60_000;

fn told(effects: &[Value]) -> Option<&Value> {
    effects.iter().find(|e| e["track"] == "maximus.last").map(|e| &e["payload"])
}

/// The connection is lost for this long.
fn back(app: &mut App, away: u64) -> Vec<Value> {
    app.send(json!({"event":"connection","up":false}));
    app.at(app.now + away, json!({"event":"connection","up":true}))
}

/// One step ran.
fn one_step() -> App {
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Next page", json!({}));
    app.done("a");
    app
}

#[test]
fn a_new_core_has_nothing_to_tell() {
    let mut app = App::new();
    assert!(told(&app.send(json!({"event":"connection","up":true}))).is_none());
    assert!(told(&back(&mut app, 5 * MINUTE)).is_none());
}

#[test]
fn it_says_what_was_asked_and_how_far_it_got() {
    let mut app = one_step();
    let effects = back(&mut app, 5 * MINUTE);
    let step = json!({"what": "Click “Next page” in Numbers", "status": "done"});
    let expected = json!({"v": 1, "epoch": 1, "title": "Chart", "state": "open", "ago": 300, "steps": [step]});
    assert_eq!(told(&effects), Some(&expected));
    let tracks: Vec<_> = effects.iter().filter_map(|e| e["track"].as_str()).collect();
    assert_eq!(tracks[..2], ["maximus.hello", "maximus.last"]);
}

/// The words come after it, or the server would answer them without knowing what they are about.
#[test]
fn it_comes_before_what_was_typed_meanwhile() {
    let mut app = one_step();
    app.send(json!({"event":"connection","up":false}));
    app.at(app.now + 3 * MINUTE, json!({"event":"typed","text":"go on"}));
    let effects = app.send(json!({"event":"connection","up":true}));
    let tracks: Vec<_> = effects.iter().filter_map(|e| e["track"].as_str()).collect();
    assert_eq!(tracks, ["maximus.hello", "maximus.last", "maximus.typed"]);
}

#[test]
fn a_step_that_was_under_way_may_have_worked() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Next page", json!({}));
    let effects = back(&mut app, 3 * MINUTE);
    assert_eq!(told(&effects).unwrap()["steps"][0]["status"], "unknown");
}

#[test]
fn a_step_that_never_ran_is_not_told() {
    let mut app = App::working();
    asking(&mut app);
    assert_eq!(told(&back(&mut app, 3 * MINUTE)).unwrap()["steps"], json!([]));
}

/// What the person wrote to somebody is in no server's memory for good, so it does not come back from here.
#[test]
fn it_never_holds_the_text_that_was_typed() {
    let mut app = App::working();
    app.act("a", json!({"kind":"type","text":"see you at nine"}));
    app.seen("a", "Title", json!({"role":"text field"}));
    app.done("a");
    let effects = back(&mut app, 3 * MINUTE);
    let last = told(&effects).unwrap();
    assert_eq!(last["steps"][0]["what"], "Type into “Title” in Numbers");
    assert!(!last.to_string().contains("nine"));
}

#[test]
fn the_end_counts_and_a_new_task_takes_its_place() {
    for (state, end) in [("done", "done"), ("failed", "failed")] {
        let mut app = one_step();
        app.task(1, 1, state);
        assert_eq!(told(&back(&mut app, 3 * MINUTE)).unwrap()["state"], end);
        app.typed("another");
        let ask = app.ask;
        app.send(json!({"event":"task","message":
            {"v":1,"epoch":1,"task":"u","rev":1,"ask":ask,"state":"working","title":"Mail"}}));
        let effects = back(&mut app, 3 * MINUTE);
        let last = told(&effects).unwrap();
        assert_eq!((&last["title"], &last["state"], &last["steps"]), (&json!("Mail"), &json!("open"), &json!([])));
    }
}

#[test]
fn it_is_forgotten_after_half_an_hour_and_with_stop_and_clear_memory() {
    assert!(told(&back(&mut one_step(), 29 * MINUTE)).is_some());
    assert!(told(&back(&mut one_step(), 31 * MINUTE)).is_none());
    for event in ["stop", "clear_memory"] {
        let mut app = one_step();
        app.event(event);
        assert!(told(&back(&mut app, 3 * MINUTE)).is_none(), "{event}");
    }
}

#[test]
fn only_the_last_steps_are_told() {
    let mut app = App::working();
    for n in 0..12 {
        let id = format!("a{n}");
        app.act(&id, json!({}));
        app.seen(&id, &format!("Page {n}"), json!({}));
        app.done(&id);
    }
    let effects = back(&mut app, 3 * MINUTE);
    let steps = told(&effects).unwrap()["steps"].as_array().unwrap();
    assert_eq!(steps.len(), 8);
    assert_eq!(steps[7]["what"], "Click “Page 11” in Numbers");
}

/// It is only something to know.
#[test]
fn it_opens_no_request() {
    let mut app = one_step();
    app.task(1, 1, "done");
    let effects = back(&mut app, 3 * MINUTE);
    assert!(told(&effects).is_some());
    assert!(!effects.iter().any(|e| e["track"] == "maximus.control" && e["payload"]["event"] == "asked"));
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":false}}));
    assert!(!common::has(&app.act("b", json!({})), "check_target"));
}
