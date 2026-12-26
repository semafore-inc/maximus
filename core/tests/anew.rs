//! The person was asked about a step, and then wrote something to Maximus. That may correct the step.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, find, has, merged, results};
use serde_json::{Value, json};

/// The step is still wanted, or not, after the words were taken up.
fn answered(app: &mut App, rev: u64, state: &str) -> Vec<Value> {
    app.task(1, rev, state)
}

fn looks(app: &mut App) -> Vec<Value> {
    app.seen("a", "Send", json!({"app":"Mail"}))
}

/// The first Return sent the correction. The second one must not say yes.
#[test]
fn an_open_question_waits_for_the_answer_to_what_they_wrote() {
    let mut app = App::working();
    let old = asking(&mut app);
    let effects = app.typed("no, to Dad");
    assert!(has(&effects, "approval_hide") && !has(&effects, "check_target"), "{effects:?}");
    assert!(!has(&app.answer(&old, true), "check_target"));
    let effects = answered(&mut app, 1, "working");
    assert!(has(&effects, "check_target"), "{effects:?}");
    let new = find(&looks(&mut app), "approval_show").unwrap().clone();
    assert_ne!(new["approval"], old["approval"]);
    // An answer to the old question is none to the new one.
    assert!(!has(&app.answer(&old, true), "check_target"));
    assert!(has(&app.answer(&new, true), "check_target"));
    assert!(has(&looks(&mut app), "perform"));
}

#[test]
fn a_correction_ends_the_question() {
    let mut app = App::working();
    asking(&mut app);
    app.typed("no, to Dad");
    let effects = answered(&mut app, 2, "working");
    assert_eq!(results(&effects), [common::ended("a", "cancelled", "request_changed")]);
}

#[test]
fn a_yes_that_they_wrote_after_waits_too() {
    let mut app = App::working();
    let card = asking(&mut app);
    app.answer(&card, true);
    app.typed("no, do not send it");
    assert!(looks(&mut app).is_empty());
    assert!(has(&answered(&mut app, 1, "working"), "check_target"));
    assert!(has(&looks(&mut app), "approval_show"));
}

#[test]
fn words_that_were_not_meant_for_the_step_bring_the_question_back() {
    let mut app = App::working();
    asking(&mut app);
    let first = app.ask;
    app.typed("hm");
    assert!(!has(&answered(&mut app, 1, "listening"), "check_target"));
    assert!(has(&answered(&mut app, 1, "ignored"), "check_target"));
    assert!(app.ask > first && has(&looks(&mut app), "approval_show"));
}

/// The server goes on with the same work, so the step is still wanted.
#[test]
fn a_step_for_the_new_words_brings_the_question_back() {
    let mut app = App::working();
    asking(&mut app);
    app.typed("and close it");
    let effects = app.act("b", json!({}));
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "a");
    assert!(has(&looks(&mut app), "approval_show"));
}

#[test]
fn it_does_not_wait_for_ever() {
    let mut app = App::working();
    asking(&mut app);
    app.typed("no, to Dad");
    let at = app.now + 4_900;
    assert!(!has(&app.at(at, json!({"event":"tick"})), "check_target"));
    let at = app.now + 200;
    assert!(has(&app.at(at, json!({"event":"tick"})), "check_target"));
    assert!(has(&looks(&mut app), "approval_show"));
}

#[test]
fn a_no_still_counts_while_it_waits() {
    let mut app = App::working();
    let card = asking(&mut app);
    app.typed("no");
    assert_eq!(results(&app.answer(&card, false)), [common::ended("a", "denied", "person_said_no")]);
}

/// They were not asked about these, so nothing changes.
#[test]
fn a_step_without_a_question_does_not_wait() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.typed("and then the other one");
    assert!(has(&app.seen("a", "Next", merged(json!({}), &json!({}))), "perform"));
}

/// Other news about the step does not bring the question back before the words are taken up.
#[test]
fn a_judgement_does_not_bring_the_question_back() {
    let mut app = App::working();
    asking(&mut app);
    app.typed("no, to Dad");
    let intent = json!({"effect":"send","asked":true,"on":{"label":"Send","role":"button"}});
    let effects = app.send(json!({"event":"judged","message":{"v":1,"epoch":1,"id":"a","intent":intent}}));
    assert!(!has(&effects, "check_target"), "{effects:?}");
    assert!(has(&answered(&mut app, 1, "working"), "check_target"));
}

/// They write while the step is still being looked at, and the question would come up right under the second Return.
#[test]
fn a_question_that_was_about_to_show_waits_too() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.typed("wait, not that");
    assert!(!has(&looks(&mut app), "approval_show"));
    assert!(has(&answered(&mut app, 1, "working"), "check_target"));
    assert!(has(&looks(&mut app), "approval_show"));
}
