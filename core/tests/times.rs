//! A result says when its step came, got its yes, began and ended. A server that measures its speed can then leave out how
//! long the person thought about a question.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, find, has};
use serde_json::{Value, json};

fn times(effects: &[Value]) -> Value {
    effects.iter().find(|e| e["track"] == "maximus.result").expect("a result")["payload"]["times"].clone()
}

#[test]
fn a_step_says_when_it_came_began_and_ended() {
    let mut app = App::working();
    app.act("a", json!({}));
    let came = app.now;
    app.now += 100;
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
    let began = app.now;
    app.now += 50;
    let effects = app.done("a");
    assert_eq!(times(&effects), json!({"came": came, "began": began, "ended": app.now}));
}

#[test]
fn a_yes_has_its_own_time() {
    let mut app = App::working();
    let shown = asking(&mut app);
    let came = app.now - 1;
    app.now += 5_000;
    app.answer(&shown, true);
    let yes = app.now;
    app.now += 20;
    assert!(has(&app.seen("a", "Send", json!({"app":"Mail"})), "perform"));
    let began = app.now;
    let effects = app.done("a");
    assert_eq!(times(&effects), json!({"came": came, "yes": yes, "began": began, "ended": app.now}));
}

#[test]
fn a_step_that_never_began_says_only_when_it_came() {
    let mut app = App::working();
    app.act("a", json!({"target":{"label":"Search","role":"button"}}));
    let came = app.now;
    assert_eq!(times(&app.seen("a", "Send", json!({"app":"Mail"}))), json!({ "came": came }));

    let mut app = App::working();
    let shown = asking(&mut app);
    let came = app.now - 1;
    assert_eq!(times(&app.answer(&shown, false)), json!({ "came": came }));

    let mut app = App::working();
    app.act("a", json!({}));
    let came = app.now;
    assert_eq!(times(&app.event("stop")), json!({ "came": came }));
}

/// Something else is there when the yes comes, so the person is asked again. Only a yes to that question counts.
#[test]
fn a_yes_to_an_older_question_is_forgotten() {
    let mut app = App::working();
    let shown = asking(&mut app);
    let came = app.now - 1;
    app.answer(&shown, true);
    let effects = app.seen("a", "Send now", json!({"app":"Mail"}));
    let again = find(&effects, "approval_show").expect("another question").clone();
    assert_eq!(times(&app.answer(&again, false)), json!({ "came": came }));
}

#[test]
fn a_step_that_is_stopped_midway_says_when_it_began() {
    let mut app = common::typing();
    let began = app.now;
    let effects = app.event("stop");
    assert_eq!(times(&effects), json!({"came": began - 1, "began": began, "ended": app.now}));
}
