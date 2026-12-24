//! Every `ask` is settled or not, and that alone decides whether a request is open. What a review found, one story each.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, ended, find, has, noise, results, screen_goes_off, task_for, typing};
use serde_json::{Value, json};

fn tick(app: &mut App, at: u64) -> Vec<Value> {
    app.at(at, json!({"event":"tick"}))
}

#[test]
fn noise_that_was_first_taken_for_work_does_not_keep_the_screen_on() {
    let mut app = App::working();
    noise(&mut app);
    app.task(1, 1, "working");
    app.task(1, 1, "ignored");
    assert!(screen_goes_off(&task_for(&mut app, "t", 1, json!(1), "done")));
}

#[test]
fn a_task_that_listens_to_noise_goes_on_after_it() {
    let mut app = typing();
    noise(&mut app);
    app.task(1, 1, "listening");
    let effects = task_for(&mut app, "x", 1, json!(2), "ignored");
    assert!(!has(&effects, "release_all") && !has(&effects, "capture"), "{effects:?}");
    app.done("a");
    assert!(has(&app.act("b", json!({"ask":1})), "check_target"));
}

#[test]
fn a_typed_request_outlives_noise_that_was_ignored_first() {
    let mut app = App::new();
    app.typed("one");
    noise(&mut app);
    assert!(!has(&task_for(&mut app, "x", 1, json!(2), "ignored"), "capture"));
    task_for(&mut app, "t", 1, json!(1), "working");
    assert!(has(&app.act("a", json!({"ask":1})), "check_target"));
}

#[test]
fn the_question_of_a_task_that_ended_is_gone() {
    for state in ["failed", "done"] {
        let mut app = App::working();
        let shown = asking(&mut app);
        noise(&mut app);
        let effects = task_for(&mut app, "t", 1, json!(1), state);
        assert!(has(&effects, "approval_hide") && !has(&effects, "capture"), "{state}");
        assert_eq!(results(&effects), [ended("a", "cancelled", "task_finished")]);
        assert!(app.answer(&shown, true).is_empty(), "{state}");
        assert!(!has(&app.seen("a", "Send", json!({"app":"Mail"})), "perform"), "{state}");
    }
}

#[test]
fn an_end_takes_away_only_the_steps_it_covers() {
    // The first step is under way, the second waits, and the third belongs to newer words.
    let mut app = typing();
    app.act("b", json!({}));
    app.typed("more");
    app.act("c", json!({}));
    let effects = task_for(&mut app, "t", 1, json!(1), "done");
    assert!(has(&effects, "release_all") && !has(&effects, "capture"));
    assert_eq!(results(&effects), [ended("b", "cancelled", "task_finished")]);
    let effects = app.send(json!({"event":"performed","id":"a","ok":false}));
    assert_eq!(results(&effects), [ended("a", "unknown", "")]);
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "c");
    // The task may go on with the newer words, but not with the old ones.
    assert_eq!(results(&app.act("d", json!({"ask":1}))), [ended("d", "stale", "old_request")]);
    assert!(results(&app.act("e", json!({}))).is_empty());

    // A step for newer words that is already under way stays as well.
    let mut app = App::working();
    app.typed("more");
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    assert!(!has(&task_for(&mut app, "t", 1, json!(1), "done"), "release_all"));
}

#[test]
fn a_step_ends_with_its_own_request() {
    // However the request is settled, a question about it goes away and a late yes does nothing.
    for (name, state) in [("x", "done"), ("x", "failed"), ("x", "ignored"), ("t", "ignored")] {
        let mut app = App::working();
        let shown = asking(&mut app);
        app.typed("more");
        app.act("b", json!({}));
        let effects = task_for(&mut app, name, 1, json!(1), state);
        assert!(has(&effects, "approval_hide") && !has(&effects, "capture"), "{name} {state}");
        assert_eq!(results(&effects), [ended("a", "cancelled", "task_finished")]);
        // The step for the newer request has its turn.
        assert_eq!(find(&effects, "check_target").unwrap()["id"], "b");
        assert!(app.answer(&shown, true).is_empty(), "{name} {state}");
    }
    // A step that is under way is let go of, even while the person still speaks.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.act("a", json!({"kind":"scroll","dx":0,"dy":50,"from_partial":true,"clause_clear":true}));
    assert!(has(&app.seen("a", "", json!({"role":"scroll area"})), "perform"));
    app.typed("more");
    let effects = task_for(&mut app, "x", 1, json!(1), "ignored");
    assert!(has(&effects, "release_all") && !has(&effects, "capture"));
}

#[test]
fn each_unsent_request_has_its_own_time() {
    let sent = |effects: &[Value]| -> Vec<Value> {
        let typed = effects.iter().filter(|e| e["track"] == "maximus.typed");
        typed.map(|e| e["payload"]["text"].clone()).collect()
    };
    let up = json!({"event":"connection","up":true});
    let mut app = App::new();
    app.send(json!({"event":"connection","up":false}));
    app.typed("send the draft");
    app.now += 3_600_000;
    app.typed("hello");
    let effects = app.send(up.clone());
    assert_eq!(sent(&effects), ["hello"]);
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);

    // Stop drops all of them, and what follows is sent.
    let mut app = App::new();
    app.send(json!({"event":"connection","up":false}));
    app.typed("send the draft");
    app.send(json!({"event":"speech","state":"started"}));
    app.event("stop");
    let effects = app.send(up.clone());
    assert!(sent(&effects).is_empty() && !has(&effects, "capture"));
    assert_eq!(common::controls(&effects), [("stop".into(), 2)]);
}

#[test]
fn noises_may_be_ignored_in_any_order() {
    let mut app = App::working();
    noise(&mut app);
    noise(&mut app);
    task_for(&mut app, "t", 1, json!(1), "done");
    assert!(!has(&task_for(&mut app, "y", 1, json!(3), "ignored"), "capture"));
    assert!(screen_goes_off(&task_for(&mut app, "x", 1, json!(2), "ignored")));
}

#[test]
fn a_lost_finish_or_correction_leaves_no_trace() {
    // The correction comes before the person stops, so the end of the old version no longer counts.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.task(1, 1, "done");
    app.task(1, 2, "working");
    assert!(!has(&app.send(json!({"event":"speech","state":"ended"})), "capture"));
    // An old version ends nothing.
    assert!(!has(&app.task(1, 1, "done"), "capture"));
    assert!(screen_goes_off(&app.task(1, 2, "done")));
}

#[test]
fn settled_is_final() {
    let mut app = App::working();
    noise(&mut app);
    task_for(&mut app, "x", 1, json!(2), "ignored");
    let heard = app.now;
    // None of this is news, or a sign that the server is there.
    for (n, state) in ["working", "asking", "done", "listening", "ignored"].into_iter().enumerate() {
        app.now = heard + 10_000 * (n as u64 + 1);
        let effects = task_for(&mut app, "t", 2, json!(2), state);
        assert!(effects.iter().all(|e| e["effect"] == "wake"), "{state}");
        let id = format!("a{n}");
        assert_eq!(results(&app.act(&id, json!({"ask":2}))), [ended(&id, "stale", "old_request")]);
    }
    assert!(!has(&tick(&mut app, heard + 59_999), "capture"));
    assert!(screen_goes_off(&tick(&mut app, heard + 60_000)));
}

#[test]
fn each_request_waits_for_its_own_answer() {
    // Nobody answers the second one. The first goes on, and late work for the second is turned down.
    let mut app = App::working();
    let start = app.now;
    app.typed("two");
    task_for(&mut app, "t", 1, json!(1), "working");
    assert!(!has(&tick(&mut app, start + 10_001), "capture"));
    assert_eq!(results(&app.act("a", json!({}))), [ended("a", "stale", "old_request")]);
    assert!(has(&app.act("b", json!({"ask":1})), "check_target"));

    // An action answers as well, for its own number and the ones before.
    let mut app = App::new();
    app.typed("one");
    app.task(1, 1, "listening");
    app.typed("two");
    app.act("a", json!({}));
    assert!(!has(&tick(&mut app, 30_000), "capture"));
    app.task(1, 1, "listening");
    assert!(results(&app.act("b", json!({"ask":1}))).is_empty());
}

#[test]
fn a_new_connection_does_not_bring_back_what_ran_out_of_time() {
    // The computer slept, so no tick came before the news of the connection.
    let up = json!({"event":"connection","up":true});
    for told_of_the_loss in [true, false] {
        let mut app = App::new();
        app.send(up.clone());
        app.typed("delete that file");
        app.now += 30_000;
        if told_of_the_loss {
            app.send(json!({"event":"connection","up":false}));
        }
        let effects = app.send(up.clone());
        assert!(!effects.iter().any(|e| e["effect"] == "capture" && e["on"] == true), "{told_of_the_loss}");
        task_for(&mut app, "t", 1, json!(1), "working");
        assert_eq!(results(&app.act("a", json!({}))), [ended("a", "stale", "no_request")]);
    }

    // An earlier request goes on, but the one that got no answer in time does not.
    let mut app = App::new();
    app.send(up.clone());
    app.typed("one");
    app.task(1, 1, "working");
    app.typed("two");
    app.send(json!({"event":"user_input","source":"mouse"}));
    app.now += 3_600_000;
    app.send(json!({"event":"connection","up":false}));
    app.send(up);
    app.send(json!({"event":"frame","frame":1,"display":1}));
    assert_eq!(results(&app.act("a", json!({}))), [ended("a", "stale", "old_request")]);
    assert!(results(&app.act("b", json!({"ask":1}))).is_empty());
}

#[test]
fn an_end_waits_only_for_its_own_words() {
    // The first request is over at once, although the person says more.
    let mut app = App::working();
    app.send(json!({"event":"speech","state":"started"}));
    task_for(&mut app, "t", 1, json!(1), "done");
    assert_eq!(results(&app.act("a", json!({"ask":1}))), [ended("a", "stale", "old_request")]);
    // Its own words are still being said, so a correction can come. The next words end them too.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.task(1, 1, "done");
    app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(results(&app.act("a", json!({"ask":1,"rev":2}))), [ended("a", "stale", "old_request")]);
    assert!(results(&app.act("b", json!({}))).is_empty());
}

#[test]
fn words_that_are_lost_with_the_server_do_not_keep_the_screen_on() {
    let speak = json!({"event":"speech","state":"started"});
    let forgot = json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":false}});
    let mut app = App::new();
    app.send(speak.clone());
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"connection","up":true}));
    assert!(screen_goes_off(&app.send(forgot)));
    let mut app = App::new();
    app.send(speak);
    app.send(json!({"event":"connection","up":false}));
    assert!(!has(&app.at(3_600_000, json!({"event":"connection","up":true})), "capture"));
    assert!(!has(&app.send(json!({"event":"speech","state":"ended"})), "capture"));
}
