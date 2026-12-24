//! Speech that was not meant for Maximus, and what it must leave alone, one story each.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, ended, has, noise, results, screen_goes_off, task_for, typing};
use serde_json::json;

#[test]
fn ignored_speech_does_not_touch_an_earlier_task() {
    // Whatever name and version the message carries.
    for (name, rev) in [("t2", 1), ("t", 1), ("t", 7)] {
        let mut app = typing();
        noise(&mut app);
        let effects = task_for(&mut app, name, rev, json!(2), "ignored");
        assert!(effects.is_empty(), "{name} {rev}: {effects:?}");
        // No answer is due any more, and the task still counts as it did.
        app.done("a");
        app.at(20_000, json!({"event":"tick"}));
        assert!(has(&app.act("b", json!({"ask":1})), "check_target"), "{name} {rev}");
        assert!(screen_goes_off(&task_for(&mut app, "t", 1, json!(1), "done")), "{name} {rev}");
    }
}

#[test]
fn ignored_speech_settles_only_itself() {
    // Whatever was said about the earlier request, or if nothing was.
    for state in [None, Some("working"), Some("listening")] {
        let mut app = App::new();
        app.typed("one");
        noise(&mut app);
        if let Some(state) = state {
            task_for(&mut app, "t", 1, json!(1), state);
        }
        assert!(!has(&task_for(&mut app, "x", 1, json!(2), "ignored"), "capture"), "{state:?}");
        assert!(screen_goes_off(&task_for(&mut app, "x", 1, json!(1), "ignored")), "{state:?}");
    }
    // While the person speaks, the request stays open.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    assert!(!has(&task_for(&mut app, "x", 1, json!(1), "ignored"), "capture"));
    assert!(screen_goes_off(&app.send(json!({"event":"speech","state":"ended"}))));
}

#[test]
fn a_task_that_took_up_newer_words_is_still_the_earlier_one() {
    let mut app = typing();
    noise(&mut app);
    app.task(1, 1, "working");
    assert!(app.task(1, 1, "ignored").is_empty());
    assert_eq!(results(&app.done("a")), [ended("a", "done", "")]);
}

#[test]
fn each_noise_is_ignored_by_its_own_number() {
    // The second noise begins before the server ignored the first.
    let mut app = typing();
    noise(&mut app);
    noise(&mut app);
    assert!(task_for(&mut app, "x", 1, json!(2), "ignored").is_empty());
    app.done("a");
    // The third request has no answer yet, so the end of the first one waits.
    assert!(!has(&task_for(&mut app, "t", 1, json!(1), "done"), "capture"));
    assert!(screen_goes_off(&task_for(&mut app, "y", 1, json!(3), "ignored")));

    // One that was not ignored still counts.
    let mut app = App::working();
    app.typed("and make it blue");
    noise(&mut app);
    task_for(&mut app, "x", 1, json!(3), "ignored");
    assert!(!has(&task_for(&mut app, "t", 1, json!(1), "done"), "capture"));
    assert!(screen_goes_off(&task_for(&mut app, "t", 1, json!(2), "done")));
}

#[test]
fn a_finished_task_does_not_keep_an_unanswered_request_open() {
    let mut app = App::working();
    let start = app.now;
    app.typed("two");
    // News of the earlier work is no answer to the newer request.
    task_for(&mut app, "t", 1, json!(1), "working");
    task_for(&mut app, "t", 1, json!(1), "done");
    assert!(!has(&app.at(start + 10_000, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(start + 10_001, json!({"event":"tick"}))));

    // Unless the task carries on after all.
    for by_task in [true, false] {
        let mut app = App::working();
        app.typed("two");
        task_for(&mut app, "t", 1, json!(1), "done");
        if by_task {
            task_for(&mut app, "t", 1, json!(2), "working");
        } else {
            app.act("a", json!({"ask":2}));
            app.seen("a", "Bar", json!({}));
            app.done("a");
        }
        assert!(!has(&app.at(20_000, json!({"event":"tick"})), "capture"), "{by_task}");
    }
}

#[test]
fn an_end_counts_even_if_a_step_has_not_ended() {
    let mut app = typing();
    noise(&mut app);
    let effects = task_for(&mut app, "t", 1, json!(1), "done");
    assert!(has(&effects, "release_all") && !has(&effects, "capture"));
    assert!(screen_goes_off(&task_for(&mut app, "x", 1, json!(2), "ignored")));
}

#[test]
fn noise_does_not_keep_a_silent_server_alive() {
    let mut app = App::working();
    let start = app.now;
    // A new request gives the server its usual time to answer, and no more.
    app.at(start + 30_000, json!({"event":"typed","text":"more"}));
    app.at(start + 45_000, json!({"event":"typed","text":"more"}));
    assert!(!has(&app.at(start + 59_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(start + 60_000, json!({"event":"tick"}))));
}

#[test]
fn a_task_that_only_listens_is_not_over() {
    let listening = || {
        let mut app = App::new();
        app.typed("one");
        app.task(1, 1, "listening");
        app
    };
    // A question on the screen, and a step under way.
    let mut app = listening();
    asking(&mut app);
    noise(&mut app);
    assert!(task_for(&mut app, "x", 1, json!(2), "ignored").is_empty());
    assert!(!has(&app.at(20_000, json!({"event":"tick"})), "approval_hide"));
    let mut app = listening();
    app.act("a", json!({"kind":"type","text":"x".repeat(2_000)}));
    app.seen("a", "Title", json!({"role":"text field"}));
    noise(&mut app);
    assert!(task_for(&mut app, "x", 1, json!(2), "ignored").is_empty());
    assert!(!has(&app.at(20_000, json!({"event":"tick"})), "release_all"));

    // The same after a correction that ended every step.
    let mut app = typing();
    app.task(1, 2, "listening");
    noise(&mut app);
    assert!(!has(&task_for(&mut app, "x", 1, json!(2), "ignored"), "capture"));
    assert!(screen_goes_off(&task_for(&mut app, "t", 2, json!(1), "done")));
}

#[test]
fn ignored_speech_is_answered_and_shows_that_the_server_is_there() {
    let mut app = App::working();
    let start = app.now;
    app.at(start + 50_000, json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    task_for(&mut app, "x", 1, json!(2), "ignored");
    let heard = app.now;
    // The noise needs no other answer, even while the earlier task listens again.
    let effects = app.at(
        heard + 20_000,
        json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":2,"ask":1,"state":"listening"}}),
    );
    assert!(!has(&effects, "capture"));

    let mut app = App::working();
    let start = app.now;
    app.at(start + 40_000, json!({"event":"typed","text":"more"}));
    task_for(&mut app, "x", 1, json!(2), "ignored");
    let heard = app.now;
    assert!(!has(&app.at(heard + 59_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(heard + 60_000, json!({"event":"tick"}))));
}

#[test]
fn ignored_speech_needs_a_readable_message_and_the_newest_number() {
    let mut app = App::new();
    app.typed("one");
    app.typed("two");
    for bad in [json!({"task":7}), json!({"rev":"1"}), json!({"task":null}), json!({"ask":1}), json!({"ask":3})] {
        let good = json!({"v":1,"epoch":1,"task":"x","rev":1,"ask":2,"state":"ignored"});
        let message = common::merged(good, &bad);
        assert!(app.send(json!({"event":"task","message":message})).is_empty(), "{bad}");
    }
    assert!(screen_goes_off(&app.task(1, 1, "ignored")));
}

#[test]
fn ignoring_an_older_noise_leaves_the_newer_request_alone() {
    let two = || {
        let mut app = App::new();
        app.typed("one");
        app.typed("two");
        app
    };
    let mut app = two();
    let start = app.now;
    task_for(&mut app, "x", 1, json!(1), "ignored");
    assert!(screen_goes_off(&app.at(start + 10_000, json!({"event":"tick"}))), "it still needs an answer");
    let mut app = two();
    app.task(1, 1, "working");
    asking(&mut app);
    assert!(task_for(&mut app, "x", 1, json!(1), "ignored").is_empty());
}

#[test]
fn ignored_words_accept_nothing_more() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.task(1, 1, "ignored");
    assert_eq!(results(&app.act("a", json!({}))), [ended("a", "stale", "old_request")]);
}

#[test]
fn a_task_that_starts_again_belongs_to_the_newer_words() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.task(1, 1, "done");
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.send(json!({"event":"speech","state":"ended"}));
    assert!(screen_goes_off(&app.task(1, 1, "ignored")));
}

#[test]
fn an_end_settles_its_request_whatever_task_it_names() {
    let mut app = typing();
    noise(&mut app);
    // It ends only the steps of its own task.
    assert!(!has(&task_for(&mut app, "x", 1, json!(1), "done"), "release_all"));
    assert_eq!(results(&app.act("b", json!({"ask":1}))), [ended("b", "stale", "old_request")]);
    let effects = task_for(&mut app, "y", 1, json!(2), "ignored");
    assert!(has(&effects, "release_all") && screen_goes_off(&effects));
}
