//! Somebody who speaks up while a step waits may want something else. The step waits for a moment, until the server has
//! had time to take up the first words.

#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, VOICE_HOLD_MS as HOLD, asking, ended, find, has, results, task_for};
use serde_json::{Value, json};

fn speech(app: &mut App, state: &str) -> Vec<Value> {
    app.send(json!({"event":"speech","state":state}))
}

fn tick(app: &mut App, at: u64) -> Vec<Value> {
    app.at(at, json!({"event":"tick"}))
}

/// A click whose control is being read when the person speaks up. Returns when that was.
fn spoken_into(app: &mut App) -> u64 {
    assert!(has(&app.act("a", json!({})), "check_target"));
    let effects = speech(app, "started");
    assert_eq!(find(&effects, "wake").unwrap()["at_ms"], app.now + HOLD);
    app.now
}

#[test]
fn a_step_waits_when_the_person_speaks_up() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    let effects = app.seen("a", "Bold", json!({}));
    assert!(!has(&effects, "perform") && results(&effects).is_empty());
    assert!(!has(&tick(&mut app, began + HOLD - 1), "check_target"));
    // The screen may have changed meanwhile, so the control is read again.
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn a_step_that_comes_after_the_voice_began_waits_for_the_rest_of_that_time() {
    let mut app = App::working();
    let older = app.ask;
    speech(&mut app, "started");
    let began = app.now;
    assert!(!has(&app.act("a", json!({"ask":older})), "check_target"));
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
}

#[test]
fn a_short_word_holds_it_too_because_the_server_hears_it_later() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    speech(&mut app, "ended");
    assert!(!has(&app.seen("a", "Bold", json!({})), "perform"));
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
}

#[test]
fn a_correction_in_that_time_takes_the_step_back() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    assert_eq!(results(&app.task(1, 2, "working")), [ended("a", "cancelled", "request_changed")]);
    let later = tick(&mut app, began + HOLD);
    assert!(!has(&later, "check_target") && !has(&later, "perform"));
}

#[test]
fn it_goes_on_at_once_if_the_words_were_for_somebody_else() {
    let mut app = App::working();
    spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    speech(&mut app, "ended");
    let ask = json!(app.ask);
    assert!(has(&task_for(&mut app, "t", 1, ask, "ignored"), "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn a_step_for_the_words_themselves_waits_no_longer_than_before() {
    let mut app = App::working();
    speech(&mut app, "started");
    app.task(1, 1, "working");
    assert!(has(&app.act("a", json!({})), "check_target"));
    let came = app.now;
    app.seen("a", "Bold", json!({}));
    assert!(has(&tick(&mut app, came + 400), "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn a_noise_after_that_time_holds_a_step_only_once_more() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    speech(&mut app, "ended");
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
    speech(&mut app, "started");
    let again = app.now;
    assert!(!has(&app.seen("a", "Bold", json!({})), "perform"));
    assert!(has(&tick(&mut app, again + HOLD), "check_target"));
}

#[test]
fn drawing_does_not_wait() {
    let mut app = App::working();
    let older = app.ask;
    speech(&mut app, "started");
    assert!(has(&app.act("d", json!({"kind":"circle","text":"here","ask":older})), "draw"));
}

#[test]
fn a_sign_of_life_does_not_end_it() {
    let mut app = App::working();
    spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    // The server also says so before it knows what the words mean.
    assert!(!has(&app.task(1, 1, "working"), "check_target"));
}

#[test]
fn it_goes_on_at_once_when_a_step_for_the_new_words_comes() {
    let mut app = App::working();
    spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    let effects = app.act("b", json!({}));
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "a");
}

/// Their words may be the yes.
#[test]
fn a_step_that_they_were_asked_about_does_not_wait() {
    let mut app = App::working();
    let shown = asking(&mut app);
    speech(&mut app, "started");
    assert!(has(&app.answer(&shown, true), "check_target"));
}

#[test]
fn a_question_does_not_come_up_while_the_person_speaks() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    assert!(!has(&app.seen("a", "Send", json!({})), "approval_show"));
    assert!(!has(&tick(&mut app, began + HOLD), "approval_show"));
}
