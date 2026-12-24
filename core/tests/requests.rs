//! When a request opens and closes, and what happens to its work, one story each.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, controls, ended, find, has, names, results, screen_goes_off};
use serde_json::{Value, json};

#[test]
fn after_stop_the_server_waits_for_the_person() {
    let mut app = App::working();
    app.event("stop");
    // A hostile server knows the new epoch and starts again by itself. Words that were under way do not count.
    app.send(json!({"event":"speech","state":"partial"}));
    app.send(json!({"event":"speech","state":"ended"}));
    assert!(app.task(2, 1, "working").is_empty());
    let effects = app.act("a", json!({"epoch":2}));
    assert!(!has(&effects, "check_target") && !has(&effects, "capture"));
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(2, 1, "working");
    assert!(has(&app.act("b", json!({"epoch":2})), "check_target"));
}

#[test]
fn the_screen_is_sent_only_while_there_is_a_request() {
    let mut app = App::new();
    assert!(!has(&app.event("tick"), "capture"));
    let effects = app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);
    app.send(json!({"event":"speech","state":"ended"}));
    let effects = app.at(app.now + 10_000, json!({"event":"tick"}));
    assert_eq!(find(&effects, "capture").unwrap()["on"], false);
    assert!(!has(&app.task(1, 1, "working"), "capture"), "the request had closed");
    assert_eq!(find(&app.typed("please"), "capture").unwrap()["on"], true);
    app.task(1, 1, "working");
    app.send(json!({"event":"connection","up":true}));
    assert_eq!(find(&app.task(1, 1, "done"), "capture").unwrap()["on"], false);
    assert!(!has(&app.task(1, 1, "working"), "capture"), "late news must not turn it on again");
    assert!(!has(&app.task(1, 2, "working"), "capture"), "the server cannot open a request");
    assert_eq!(find(&app.typed("more"), "capture").unwrap()["on"], true);
    app.task(1, 1, "working");
    assert!(has(&app.act("a", json!({})), "check_target"), "the person asked for more of the same");
}

#[test]
fn typing_opens_a_request_and_clearing_memory_does_not() {
    let mut app = App::new();
    app.event("clear_memory");
    app.task(1, 1, "working");
    assert_eq!(results(&app.act("a", json!({}))), [ended("a", "stale", "no_request")]);
    assert!(!has(&app.typed("  "), "send"));
    let effects = app.typed("use blue");
    let payload = json!({"v":1,"epoch":1,"ask":1,"text":"use blue"});
    assert_eq!(find(&effects, "send").unwrap(), &json!({"effect":"send","track":"maximus.typed","payload":payload}));
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);
}

#[test]
fn a_finished_task_closes_the_request_unless_the_person_is_speaking() {
    let mut app = App::working();
    app.task(1, 1, "done");
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t2","rev":1,"ask":app.ask,"state":"working"}}));
    assert_eq!(results(&app.act("a", json!({"task":"t2"}))), [ended("a", "stale", "no_request")]);

    let mut app = App::working();
    app.send(json!({"event":"speech","state":"started"}));
    // Sent before the server heard the new words, so it repeats the older number.
    app.ask = 1;
    app.task(1, 1, "done");
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(1, 1, "done");
    app.ask = 2;
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t2","rev":1,"ask":app.ask,"state":"working"}}));
    assert!(has(&app.act("a", json!({"task":"t2"})), "check_target"), "the new words were a new request");
}

#[test]
fn a_server_that_forgot_starts_clean() {
    let mut app = App::working();
    let shown = asking(&mut app);
    let ready = |resumed: Value| json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":resumed}});
    assert!(!has(&app.send(ready(json!(true))), "approval_hide"));
    let effects = app.send(ready(json!(false)));
    assert!(has(&effects, "approval_hide"));
    assert_eq!(results(&effects), [ended("a", "cancelled", "not_resumed")]);
    assert!(!has(&app.answer(&shown, true), "check_target"));
    app.task(1, 5, "working");
    assert_eq!(results(&app.act("b", json!({"rev":5}))), [ended("b", "stale", "unknown_task")]);
}

#[test]
fn coming_back_does_not_open_a_request() {
    let mut app = App::new();
    app.send(json!({"event":"connection","up":true}));
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true}}));
    app.task(1, 1, "working");
    assert!(!has(&app.act("a", json!({})), "check_target"));
}

#[test]
fn an_unanswered_request_waits_until_the_person_stops_speaking() {
    let mut app = App::new();
    let effects = app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(controls_named(&effects, "asked"), 1);
    assert!(!has(&app.at(60_000, json!({"event":"tick"})), "capture"));
    app.at(60_001, json!({"event":"speech","state":"ended"}));
    assert!(!has(&app.at(70_000, json!({"event":"tick"})), "capture"));
    assert_eq!(find(&app.at(70_001, json!({"event":"tick"})), "capture").unwrap()["on"], false);
}

#[test]
fn a_server_that_goes_silent_loses_the_request() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    app.done("a");
    let heard = app.now - 2;
    assert!(!has(&app.at(heard + 59_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(heard + 60_000, json!({"event":"tick"}))));
    assert_eq!(results(&app.act("b", json!({}))), [ended("b", "stale", "no_request")]);
}

#[test]
fn any_readable_message_shows_that_the_server_is_there() {
    let task = json!({"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"state":"working"});
    let say = json!({"v":1,"epoch":1,"task":"t","text":"Still looking"});
    let draw = json!({"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"id":"d","frame":1,"display":1,"kind":"clear"});
    for (name, good) in [("task", task), ("say", say), ("action", draw)] {
        let news = |change: Value| json!({"event":name,"message":common::merged(good.clone(), &change)});
        let mut app = App::working();
        let start = app.now;
        app.at(start + 50_000, news(json!({})));
        assert!(!has(&app.at(start + 109_999, json!({"event":"tick"})), "capture"), "{name}");
        assert!(screen_goes_off(&app.at(start + 110_000, json!({"event":"tick"}))), "{name}");

        for bad in [
            json!({"epoch":2}),
            json!({"epoch":0}),
            json!({"v":2}),
            json!({"task":7}),
            json!({"ask":0}),
            json!({"ask":2}),
        ] {
            if name == "say" && bad.get("ask").is_some() {
                continue;
            }
            let mut app = App::working();
            let start = app.now;
            app.at(start + 50_000, news(bad.clone()));
            assert!(screen_goes_off(&app.at(start + 60_000, json!({"event":"tick"}))), "{name} {bad}");
        }
    }
}

#[test]
fn silence_does_not_count_while_a_question_is_open() {
    let mut app = App::working();
    let start = app.now;
    app.act("a", json!({}));
    app.at(start + 10_001, json!({"event":"tick"}));
    app.at(
        start + 20_001,
        json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"state":"asking"}}),
    );
    app.act("b", json!({}));
    // `b` arrived last. Ten seconds pass, then a question stands for an hour.
    let heard = app.now;
    app.at(heard + 4_000, json!({"event":"tick"}));
    let effects = app.seen("b", "Send", json!({"app":"Mail"}));
    let shown = find(&effects, "approval_show").unwrap().clone();
    let asked_at = app.now;
    assert!(app.at(asked_at + 3_600_000, json!({"event":"tick"})).is_empty());
    let effects = app.answer(&shown, false);
    assert!(!has(&effects, "capture"));
    let left = 60_000 - (asked_at - heard);
    let answered = app.now;
    assert!(!has(&app.at(answered + left - 1, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(answered + left, json!({"event":"tick"}))));
}

#[test]
fn silence_does_not_count_while_the_person_speaks_or_works() {
    let mut app = App::working();
    let heard = app.now;
    app.at(heard + 30_000, json!({"event":"speech","state":"started"}));
    assert!(!has(&app.at(heard + 500_000, json!({"event":"tick"})), "capture"));
    app.at(heard + 500_000, json!({"event":"speech","state":"ended"}));
    // Half of the time is left. The person then uses the mouse for a minute, and pauses.
    for second in 500..=560 {
        let effects = app.at(heard + second * 1_000, json!({"event":"user_input","source":"mouse"}));
        assert!(!has(&effects, "capture"));
    }
    let paused = heard + 561_500;
    assert_eq!(controls(&app.at(paused, json!({"event":"tick"}))), [("resume".into(), 1)]);
    assert!(!has(&app.at(paused + 29_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(paused + 30_000, json!({"event":"tick"}))));
}

#[test]
fn a_new_request_and_a_new_connection_start_the_silence_again() {
    let mut app = App::working();
    let start = app.now;
    app.at(start + 50_000, json!({"event":"connection","up":true}));
    assert!(!has(&app.at(start + 109_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(start + 110_000, json!({"event":"tick"}))));

    let mut app = App::working();
    let start = app.now;
    app.at(start + 55_000, json!({"event":"typed","text":"more"}));
    assert!(!has(&app.at(start + 64_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(start + 65_000, json!({"event":"tick"}))), "nobody answered the new request");
}

#[test]
fn the_wait_for_a_silent_server_can_be_set() {
    let mut app = App::working();
    app.send(json!({"event":"settings","settings":{"request_idle_ms":25_000}}));
    let start = app.now;
    assert!(screen_goes_off(&app.at(start + 25_000, json!({"event":"tick"}))));
}

#[test]
fn the_core_asks_to_be_woken_when_the_silence_is_too_long() {
    let mut app = App::working();
    let start = app.now;
    assert!(screen_goes_off(&app.wait()));
    assert_eq!(app.now, start + 60_000);
}

fn task_for(app: &mut App, name: &str, rev: u64, ask: Value, state: &str) -> Vec<Value> {
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":name,"rev":rev,"ask":ask,"state":state}}))
}

#[test]
fn late_work_from_a_closed_request_never_runs() {
    let mut app = App::new();
    app.typed("click the thing");
    app.at(20_000, json!({"event":"tick"}));
    app.typed("what is this");
    task_for(&mut app, "old", 1, json!(1), "working");
    assert_eq!(results(&app.act("a", json!({"task":"old","ask":1}))), [ended("a", "stale", "old_request")]);
    assert_eq!(results(&app.act("b", json!({"task":"old"}))), [ended("b", "stale", "unknown_task")]);

    // The same after a request that finished as it should.
    let mut app = App::working();
    app.task(1, 1, "done");
    app.typed("two");
    task_for(&mut app, "t", 1, json!(1), "working");
    assert_eq!(results(&app.act("a", json!({"ask":1}))), [ended("a", "stale", "old_request")]);
    assert_eq!(results(&app.act("b", json!({}))), [ended("b", "stale", "task_finished")]);
}

#[test]
fn a_number_the_person_never_reached_does_not_count() {
    let mut app = App::new();
    app.typed("please");
    for ask in [json!(0), json!(2), json!("1"), json!(1.5), Value::Null] {
        assert!(task_for(&mut app, "t", 1, ask.clone(), "working").is_empty(), "{ask}");
    }
    app.task(1, 1, "working");
    for (id, ask) in [("a", json!(0)), ("b", json!(2)), ("c", json!("1")), ("d", Value::Null)] {
        assert_eq!(results(&app.act(id, json!({"ask":ask}))), [ended(id, "stale", "old_request")]);
    }
}

#[test]
fn work_goes_on_while_the_person_adds_to_an_open_request() {
    let mut app = App::working();
    app.typed("and make it blue");
    assert!(has(&app.act("a", json!({"ask":1})), "check_target"));
    app.seen("a", "Bar", json!({}));
    app.done("a");
    app.task(1, 1, "working");
    // News from before the server heard the rest neither ends nor replaces what came of it.
    assert!(task_for(&mut app, "t", 1, json!(1), "done").is_empty());
    assert!(task_for(&mut app, "other", 1, json!(1), "working").is_empty());
    assert!(has(&app.act("b", json!({})), "check_target"));
}

fn forgot() -> Value {
    json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":false}})
}

fn reconnect(app: &mut App) -> Vec<Value> {
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"connection","up":true}))
}

#[test]
fn a_request_the_server_forgot_is_closed() {
    let mut app = App::working();
    reconnect(&mut app);
    let effects = app.send(forgot());
    assert!(screen_goes_off(&effects));
    let bar = find(&effects, "bar").unwrap();
    assert_eq!(
        (bar["state"].as_str(), bar["text"].as_str()),
        (Some("idle"), Some("The connection was lost. Please ask again"))
    );
    app.send(json!({"event":"frame","frame":2,"display":1}));
    task_for(&mut app, "new", 1, json!(1), "working");
    assert_eq!(results(&app.act("a", json!({"task":"new","frame":2}))), [ended("a", "stale", "no_request")]);
    // Asking again takes the notice away.
    assert_eq!(find(&app.typed("please"), "bar").unwrap()["text"], "");

    // Without a request there is nothing to repeat.
    let mut app = App::new();
    app.send(json!({"event":"connection","up":true}));
    assert!(!has(&app.send(forgot()), "bar"));
}

#[test]
fn a_request_the_new_server_heard_in_full_stays_open() {
    let speak = json!({"event":"speech","state":"started"});
    let typed = json!({"event":"typed","text":"more"});
    let resume = json!({"event":"resume"});
    // What is typed waits for the connection. What is said is lost without one.
    for (offline, stays) in [(&typed, true), (&speak, false), (&resume, false)] {
        let mut app = App::working();
        app.send(json!({"event":"connection","up":false}));
        app.send(offline.clone());
        app.send(json!({"event":"connection","up":true}));
        assert_eq!(!screen_goes_off(&app.send(forgot())), stays, "{offline}");
    }
    for online in [&typed, &speak, &resume] {
        let mut app = App::working();
        reconnect(&mut app);
        app.send(online.clone());
        assert!(!screen_goes_off(&app.send(forgot())), "{online}");
        // Work from before the new request is no longer part of it.
        assert_eq!(results(&app.act("a", json!({"ask":1}))), [ended("a", "stale", "old_request")]);
    }
    // Sent on a connection that was then lost as well.
    let mut app = App::working();
    app.send(json!({"event":"connection","up":false}));
    app.send(typed);
    app.send(json!({"event":"connection","up":true}));
    reconnect(&mut app);
    assert!(screen_goes_off(&app.send(forgot())));
}

/// A long text is being typed as `a`.
fn typing() -> App {
    let mut app = App::working();
    app.act("a", json!({"kind":"type","text":"x".repeat(20_000)}));
    assert!(has(&app.seen("a", "Title", json!({"role":"text field"})), "perform"));
    app
}

#[test]
fn closing_a_request_lets_go_of_what_is_under_way() {
    for state in ["done", "failed", "ignored"] {
        let mut app = typing();
        assert!(has(&app.task(1, 1, state), "release_all"), "{state}");
        let effects = app.send(json!({"event":"performed","id":"a","ok":false}));
        assert_eq!(results(&effects), [ended("a", "unknown", "")]);
    }
    let mut app = typing();
    let start = app.now;
    assert!(has(&app.at(start + 60_000, json!({"event":"tick"})), "release_all"), "silence");
    let mut app = typing();
    assert!(has(&app.send(forgot()), "release_all"), "forgotten");
}

#[test]
fn a_correction_lets_go_and_the_new_steps_still_run() {
    for by_task in [true, false] {
        let mut app = typing();
        if by_task {
            assert!(has(&app.task(1, 2, "working"), "release_all"));
            assert!(!has(&app.task(1, 2, "working"), "release_all"), "only once");
        }
        assert_eq!(has(&app.act("b", json!({"rev":2})), "release_all"), !by_task);
        let effects = app.send(json!({"event":"performed","id":"a","ok":false}));
        assert_eq!(results(&effects), [ended("a", "unknown", "")], "the new step is not cancelled");
        assert_eq!(find(&effects, "check_target").unwrap()["id"], "b");
    }
    // An app that never reports it does not hold up the new steps for long.
    let mut app = typing();
    app.task(1, 2, "working");
    let start = app.now;
    app.act("b", json!({"rev":2}));
    assert!(!has(&app.at(start + 4_999, json!({"event":"tick"})), "check_target"));
    assert!(has(&app.at(start + 5_000, json!({"event":"tick"})), "check_target"));
    // More of the same request does not interrupt anything.
    let mut app = typing();
    assert!(!has(&app.task(1, 1, "working"), "release_all"));
}

#[test]
fn listening_does_not_answer_a_request() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "listening");
    app.send(json!({"event":"speech","state":"ended"}));
    let start = app.now;
    app.at(
        start + 5_000,
        json!({"event":"task","message":
        {"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"state":"listening"}}),
    );
    assert!(!has(&app.at(start + 9_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(start + 10_000, json!({"event":"tick"}))));
    for state in ["working", "asking"] {
        let mut app = App::new();
        app.typed("please");
        app.task(1, 1, state);
        assert!(!has(&app.at(20_000, json!({"event":"tick"})), "capture"), "{state}");
    }
}

#[test]
fn stop_also_ends_the_speech() {
    let mut app = App::working();
    app.send(json!({"event":"speech","state":"started"}));
    app.event("stop");
    // The app stopped listening, so no `ended` follows.
    app.typed("please");
    assert!(screen_goes_off(&app.at(app.now + 10_000, json!({"event":"tick"}))));
}

#[test]
fn a_finish_during_speech_closes_the_request_when_the_person_stops() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.act("a", json!({}));
    let effects = app.task(1, 1, "done");
    assert!(!has(&effects, "capture"));
    assert_eq!(results(&effects), [ended("a", "cancelled", "task_finished")]);
    assert_eq!(results(&app.act("b", json!({}))), [ended("b", "stale", "task_finished")]);
    assert!(screen_goes_off(&app.send(json!({"event":"speech","state":"ended"}))));
}

#[test]
fn what_ran_out_of_time_is_over_even_if_the_tick_is_late() {
    // The request closed before the control was read.
    let mut app = App::working();
    app.act("a", json!({}));
    app.now += 59_999;
    let effects = app.seen("a", "Bold", json!({}));
    assert!(screen_goes_off(&effects) && !has(&effects, "perform"));

    // The look took too long.
    let mut app = App::working();
    app.act("a", json!({}));
    app.now += 4_999;
    assert_eq!(results(&app.seen("a", "Bold", json!({}))), [ended("a", "failed", "target_not_read")]);

    // Stop still lets go before anything else.
    let mut app = typing();
    let effects = app.at(app.now + 10_000_000, json!({"event":"stop"}));
    assert_eq!(names(&effects)[0], "release_all");
}

/// Speech that was not meant for Maximus.
fn noise(app: &mut App) {
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
}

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
fn ignored_speech_closes_a_request_without_unfinished_work() {
    // The task it answers is its own, or one that only listens, or there is none.
    for (state, ask) in [("working", 2), ("listening", 1), ("listening", 2)] {
        let mut app = App::new();
        app.typed("one");
        app.typed("two");
        task_for(&mut app, "t", 1, json!(ask), state);
        assert!(screen_goes_off(&task_for(&mut app, "x", 1, json!(2), "ignored")), "{state} {ask}");
    }
    let mut app = App::new();
    noise(&mut app);
    assert!(screen_goes_off(&task_for(&mut app, "x", 1, json!(1), "ignored")));
    // While the person speaks, it waits like every other ending.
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
    task_for(&mut app, "t", 1, json!(1), "done");
    assert!(!has(&app.at(start + 10_000, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(start + 10_001, json!({"event":"tick"}))));

    // Unless the task carries on after all.
    for by_task in [true, false] {
        let mut app = App::working();
        app.typed("two");
        task_for(&mut app, "t", 1, json!(1), "done");
        if by_task {
            task_for(&mut app, "t", 1, json!(1), "working");
        } else {
            app.act("a", json!({"ask":2}));
            app.seen("a", "Bar", json!({}));
            app.done("a");
        }
        assert!(!has(&app.at(20_000, json!({"event":"tick"})), "capture"), "{by_task}");
    }
}

#[test]
fn a_finish_during_speech_lets_go_at_once() {
    let mut app = typing();
    app.send(json!({"event":"speech","state":"started"}));
    let effects = app.task(1, 1, "done");
    assert!(has(&effects, "release_all") && !has(&effects, "capture"));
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
fn a_piece_of_speech_alone_changes_nothing() {
    let partial = json!({"event":"speech","state":"partial"});
    let mut app = App::new();
    app.typed("please");
    app.send(partial.clone());
    assert!(screen_goes_off(&app.at(10_001, json!({"event":"tick"}))), "nobody is speaking");

    let mut app = App::working();
    noise(&mut app);
    let start = app.now;
    app.send(partial);
    assert!(screen_goes_off(&app.at(start + 60_000, json!({"event":"tick"}))), "the speech had ended");
}

#[test]
fn a_request_does_not_outlast_a_long_time_without_a_connection() {
    let down = |app: &mut App| app.send(json!({"event":"connection","up":false}));
    let up = json!({"event":"connection","up":true});
    for (gone, stays) in [(60_000, true), (60_001, false)] {
        let mut app = App::working();
        down(&mut app);
        let effects = app.at(app.now + gone, up.clone());
        assert_eq!(has(&effects, "capture"), stays, "{gone}");
        let text = find(&effects, "bar").unwrap()["text"].clone();
        assert_eq!(text == "The connection was lost. Please ask again", !stays);
        assert!(!has(&app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true}})), "capture"));
    }
    // What was typed in the meantime counts from then, and is not sent once it is too old.
    for (waited, stays) in [(60_000, true), (60_001, false)] {
        let mut app = App::working();
        down(&mut app);
        app.now += 3_600_000;
        app.typed("make it blue");
        let effects = app.at(app.now + waited, up.clone());
        assert_eq!(has(&effects, "capture"), stays, "{waited}");
        assert_eq!(effects.iter().any(|e| e["track"] == "maximus.typed"), stays, "{waited}");
    }
    // The computer slept, so the loss was noticed only when it woke up.
    let mut app = App::working();
    assert!(screen_goes_off(&app.at(3_600_000, json!({"event":"connection","up":false}))));
    assert!(!has(&app.send(up.clone()), "capture"));
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.at(3_600_000, up.clone());
    assert!(screen_goes_off(&effects), "even if no loss was ever reported");
    let tracks: Vec<_> = effects.iter().filter(|e| e["effect"] == "send").map(|e| &e["track"]).collect();
    assert_eq!(tracks, ["maximus.hello", "maximus.result"]);
    // Nothing is sent into a connection that is gone.
    let mut app = App::working();
    app.act("a", json!({}));
    assert!(!has(&app.at(3_600_000, json!({"event":"connection","up":false})), "send"));
    assert_eq!(results(&app.send(up)), [ended("a", "cancelled", "connection_lost")]);
}

#[test]
fn the_wait_for_an_answer_starts_again_on_a_new_connection() {
    let mut app = App::new();
    app.typed("please");
    app.at(9_000, json!({"event":"connection","up":false}));
    app.at(9_500, json!({"event":"connection","up":true}));
    assert!(!has(&app.at(19_499, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(19_500, json!({"event":"tick"}))));
}

#[test]
fn a_correction_forgets_a_held_finish() {
    for by_task in [true, false] {
        let mut app = App::working();
        app.send(json!({"event":"speech","state":"started"}));
        app.task(1, 1, "done");
        if by_task {
            app.task(1, 2, "listening");
        }
        assert!(has(&app.act("a", json!({"rev":2})), "check_target"));
        let effects = app.send(json!({"event":"speech","state":"ended"}));
        assert!(!has(&effects, "capture") && results(&effects).is_empty(), "{by_task}");
        assert!(has(&app.seen("a", "Bar", json!({})), "perform"));
    }
}

fn controls_named(effects: &[Value], name: &str) -> usize {
    controls(effects).iter().filter(|(event, _)| event == name).count()
}
