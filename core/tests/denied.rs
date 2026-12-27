//! A no covers the same step under a new `id`, until the person asks for something again.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, ended, find, has, noise, results, task_for};
use serde_json::{Value, json};

/// "Send" in a mail app was asked about as `a`, and the person said no.
fn denied() -> App {
    let mut app = App::working();
    let shown = asking(&mut app);
    assert_eq!(results(&app.answer(&shown, false)), [ended("a", "denied", "person_said_no")]);
    app
}

/// Proposes a step and lets the app read "Send" in the mail app, with these fields changed.
fn again(app: &mut App, id: &str, action: Value, control: &Value) -> Vec<Value> {
    app.act(id, action);
    app.seen(id, "Send", common::merged(json!({"app":"Mail"}), control))
}

fn is_denied(effects: &[Value], id: &str) -> bool {
    results(effects) == [ended(id, "denied", "already_denied")] && !has(effects, "approval_show")
}

#[test]
fn the_same_step_is_not_asked_about_again() {
    let mut app = denied();
    // Another picture, point, `rev`, and a page that was drawn again.
    assert!(is_denied(&again(&mut app, "b", json!({}), &json!({})), "b"));
    let action = json!({"rev":2,"frame":9,"x":6,"y":7,"from_partial":false,"clause_clear":true});
    assert!(is_denied(&again(&mut app, "c", action, &json!({"element":"two"})), "c"));
    // Steps that were planned behind it do not run either.
    app.act("d", json!({"rev":2}));
    app.act("e", json!({"rev":2}));
    let effects = app.seen("d", "Send", json!({"app":"Mail"}));
    let behind = ended("e", "cancelled", "earlier_step_did_not_finish");
    assert_eq!(results(&effects), [ended("d", "denied", "already_denied"), behind]);
}

#[test]
fn anything_else_that_was_shown_makes_it_another_step() {
    let context = json!([{"name":"To","value":"sam@example.com"}]);
    for (action, control) in [
        (json!({}), json!({"label":"Delete"})),
        (json!({}), json!({"app":"Other mail"})),
        (json!({}), json!({"window":"Another letter"})),
        (json!({}), json!({"value":"something"})),
        (json!({}), json!({"context":context})),
        (json!({"kind":"double_click"}), json!({})),
        (json!({"kind":"key","keys":["return"]}), json!({})),
        (json!({"kind":"type","text":"hi\n"}), json!({})),
    ] {
        let effects = again(&mut denied(), "b", action.clone(), &control);
        assert!(has(&effects, "approval_show"), "{action} {control}");
    }
}

#[test]
fn a_long_name_that_ends_differently_is_another_step() {
    let mut app = App::working();
    let long = "Send ".repeat(30);
    app.act("a", json!({}));
    let shown = find(&app.seen("a", &format!("{long}a"), json!({"app":"Mail"})), "approval_show").unwrap().clone();
    app.answer(&shown, false);
    app.act("b", json!({}));
    let other = app.seen("b", &format!("{long}b"), json!({"app":"Mail"}));
    assert_eq!(shown["summary"], find(&other, "approval_show").unwrap()["summary"]);
}

#[test]
fn a_new_request_lifts_it() {
    // For words, only once the server takes them up.
    let speaks = |app: &mut App| noise(app);
    let types = |app: &mut App| drop(app.typed("send it after all"));
    let resumes = |app: &mut App| drop(app.event("resume"));
    for ask in [&speaks as &dyn Fn(&mut App), &types, &resumes] {
        let mut app = denied();
        ask(&mut app);
        app.task(1, 1, "working");
        assert!(has(&again(&mut app, "b", json!({}), &json!({})), "approval_show"));
    }
}

#[test]
fn typed_text_and_resume_lift_it_at_once() {
    let mut app = denied();
    app.event("resume");
    assert!(has(&again(&mut app, "b", json!({"ask":1}), &json!({})), "approval_show"));
    // After typed words, the question comes up when the server has taken them up.
    let mut app = denied();
    app.typed("yes, send it");
    assert!(results(&again(&mut app, "b", json!({"ask":1}), &json!({}))).is_empty());
    assert!(has(&app.task(1, 1, "working"), "check_target"));
    assert!(has(&app.seen("b", "Send", json!({"app":"Mail"})), "approval_show"));
}

#[test]
fn a_noise_does_not_lift_it() {
    let mut app = denied();
    noise(&mut app);
    app.now += common::VOICE_HOLD_MS;
    assert!(is_denied(&again(&mut app, "b", json!({"ask":1}), &json!({})), "b"));
    // Nothing that is no answer to the noise changes that, and more work on the older request is none.
    for (state, ask) in [("listening", 2), ("working", 1), ("ignored", 2)] {
        task_for(&mut app, "t", 1, json!(ask), state);
        assert!(is_denied(&again(&mut app, state, json!({"ask":1}), &json!({})), state));
    }
}

#[test]
fn words_that_the_server_takes_up_lift_it() {
    for state in ["working", "asking", "failed"] {
        let mut app = denied();
        noise(&mut app);
        noise(&mut app);
        task_for(&mut app, "t", 1, json!(2), state);
        assert!(has(&again(&mut app, "b", json!({"ask":3}), &json!({})), "approval_show"), "{state}");
    }
    // The step itself answers them.
    let mut app = denied();
    noise(&mut app);
    assert!(has(&again(&mut app, "b", json!({"ask":2}), &json!({})), "approval_show"));
}

#[test]
fn a_no_after_the_words_is_not_lifted_by_their_answer() {
    let mut app = App::working();
    noise(&mut app);
    app.now += common::VOICE_HOLD_MS;
    app.act("a", json!({"ask":1}));
    let shown = find(&app.seen("a", "Send", json!({"app":"Mail"})), "approval_show").unwrap().clone();
    app.answer(&shown, false);
    app.task(1, 1, "working");
    assert!(is_denied(&again(&mut app, "b", json!({}), &json!({})), "b"));
}

#[test]
fn nothing_else_lifts_it() {
    // Another task, more news and the person's own mouse are no new request.
    let mut app = denied();
    app.send(json!({"event":"user_input","source":"mouse"}));
    app.now += 2_000;
    app.event("tick");
    task_for(&mut app, "u", 1, json!(1), "working");
    assert!(is_denied(&again(&mut app, "b", json!({"task":"u"}), &json!({})), "b"));
    // A lost connection is none either.
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"connection","up":true}));
    app.send(json!({"event":"frame","frame":3,"display":1}));
    assert!(is_denied(&again(&mut app, "c", json!({"task":"u","frame":3}), &json!({})), "c"));
}

#[test]
fn a_yes_and_a_harmless_step_are_not_held_back() {
    let mut app = denied();
    app.act("b", json!({}));
    assert!(has(&app.seen("b", "Bar", json!({})), "perform"));
    app.done("b");
    // The same step twice after a yes: each one is asked about.
    for id in ["c", "d"] {
        app.act(id, json!({}));
        let shown = find(&app.seen(id, "Delete", json!({})), "approval_show").unwrap().clone();
        app.answer(&shown, true);
        assert!(has(&app.seen(id, "Delete", json!({})), "perform"));
        app.done(id);
    }
}

#[test]
fn the_warning_that_it_may_repeat_makes_no_difference() {
    let mut app = denied();
    // Another way to the same words: it was agreed to, and nobody knows whether it happened.
    app.act("b", json!({}));
    let shown = find(&app.seen("b", "Delete", json!({})), "approval_show").unwrap().clone();
    app.answer(&shown, true);
    app.seen("b", "Delete", json!({}));
    app.send(json!({"event":"performed","id":"b","ok":false,"partial":true}));
    app.act("c", json!({}));
    let shown = find(&app.seen("c", "Delete", json!({})), "approval_show").unwrap().clone();
    assert!(shown["details"].to_string().contains("may already have happened"));
    app.answer(&shown, false);
    app.act("d", json!({}));
    assert!(is_denied(&app.seen("d", "Delete", json!({})), "d"));
}

#[test]
fn only_the_last_64_are_remembered() {
    let mut app = denied();
    let deny = |app: &mut App, n: usize| {
        let id = format!("n{n}");
        app.act(&id, json!({}));
        let shown = find(&app.seen(&id, &format!("Send {n}"), json!({"app":"Mail"})), "approval_show").unwrap().clone();
        app.answer(&shown, false);
    };
    (0..63).for_each(|n| deny(&mut app, n));
    assert!(is_denied(&again(&mut app, "b", json!({}), &json!({})), "b"));
    deny(&mut app, 63);
    assert!(has(&again(&mut app, "c", json!({}), &json!({})), "approval_show"));
}

#[test]
fn a_no_holds_when_the_same_step_needs_no_question_any_more() {
    // What was shown does not say what sort of control it is, and the page can change that.
    let mut app = App::working();
    app.act("a", json!({}));
    let shown = find(&app.seen("a", "Buy milk", json!({"role":"button"})), "approval_show").unwrap().clone();
    app.answer(&shown, false);
    app.act("b", json!({}));
    assert!(is_denied(&app.seen("b", "Buy milk", json!({"role":"check box"})), "b"));
}

#[test]
fn a_no_counts_although_the_page_was_drawn_again() {
    let mut app = App::working();
    let shown = asking(&mut app);
    // The question goes away to look again, at the moment the person says no.
    let effects = app.seen("a", "Send", json!({"app":"Mail","element":"two"}));
    assert!(has(&effects, "approval_hide"));
    assert_eq!(find(&effects, "bar").unwrap()["state"], "working");
    let effects = app.answer(&shown, false);
    assert_eq!(results(&effects), [ended("a", "denied", "person_said_no")]);
    assert!(!has(&effects, "approval_hide"), "it is hidden already");
    assert!(is_denied(&again(&mut app, "b", json!({}), &json!({"element":"two"})), "b"));

    // A yes at that moment is for the old control, and an older question than the last one counts for nothing.
    let mut app = App::working();
    let first = asking(&mut app);
    app.seen("a", "Send", json!({"app":"Mail","element":"two"}));
    assert!(app.answer(&first, true).is_empty());
    assert!(has(&app.seen("a", "Send", json!({"app":"Mail","element":"two"})), "approval_show"));
    assert!(app.answer(&first, false).is_empty());
}
