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
        assert!(has(&app.typed("more"), "approval_hide"), "{name} {state}");
        app.act("b", json!({}));
        let effects = task_for(&mut app, name, 1, json!(1), state);
        assert!(!has(&effects, "capture"), "{name} {state}");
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
    for (n, state) in ["working", "asking", "listening", "ignored"].into_iter().enumerate() {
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
    app.task(1, 1, "working");
    app.typed("two");
    app.act("a", json!({}));
    assert!(!has(&tick(&mut app, 30_000), "capture"));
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
    app.now += 30_000;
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

#[test]
fn a_late_withdrawal_still_takes_the_question_away() {
    for (state, rev) in [("failed", 2), ("done", 1)] {
        let mut app = App::working();
        let shown = asking(&mut app);
        noise(&mut app);
        app.task(1, 1, "listening");
        app.now += 10_500;
        task_for(&mut app, "t", 1, json!(1), "working");
        // Its own number ran out of time. It is still the end of what came before.
        let effects = task_for(&mut app, "t", rev, json!(2), state);
        assert!(has(&effects, "approval_hide") && screen_goes_off(&effects), "{state}");
        assert_eq!(results(&effects), [ended("a", "cancelled", "task_finished")]);
        assert!(app.answer(&shown, true).is_empty());
        assert!(!has(&app.seen("a", "Send", json!({"app":"Mail"})), "perform"));
    }
}

#[test]
fn a_late_withdrawal_only_takes_away() {
    let waiting = || {
        let mut app = App::working();
        app.typed("two");
        app.typed("three");
        app.act("a", json!({"ask":1}));
        app.act("b", json!({"ask":3}));
        task_for(&mut app, "x", 1, json!(2), "ignored");
        app
    };
    // Not from another task, an older version, another epoch or for a number that was never given.
    for bad in [json!({"task":"x"}), json!({"rev":0}), json!({"epoch":2}), json!({"ask":4}), json!({"v":2})] {
        let mut app = waiting();
        let good = json!({"v":1,"epoch":1,"task":"t","rev":1,"ask":2,"state":"failed"});
        let effects = app.send(json!({"event":"task","message":common::merged(good, &bad)}));
        assert!(effects.is_empty(), "{bad}: {effects:?}");
    }
    // The step for the newer request goes on, under the version it was planned for.
    let mut app = waiting();
    let heard = app.now;
    let effects = task_for(&mut app, "t", 5, json!(2), "failed");
    assert_eq!(results(&effects), [ended("a", "cancelled", "task_finished")]);
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "b");
    assert!(results(&app.act("c", json!({}))).is_empty());
    // It is no sign of life.
    let mut app = waiting();
    app.now = heard + 30_000;
    task_for(&mut app, "t", 1, json!(2), "failed");
    assert!(screen_goes_off(&tick(&mut app, heard + 60_000)));
}

#[test]
fn a_wanted_task_is_not_late_because_of_noise() {
    let mut app = App::working();
    app.typed("two");
    noise(&mut app);
    task_for(&mut app, "t", 1, json!(3), "listening");
    task_for(&mut app, "x", 1, json!(3), "ignored");
    task_for(&mut app, "t2", 1, json!(2), "working");
    assert!(has(&app.act("a", json!({"task":"t2","ask":2})), "check_target"));

    // The same if the noise was taken for work first.
    let mut app = App::working();
    app.typed("two");
    noise(&mut app);
    task_for(&mut app, "t", 1, json!(3), "working");
    task_for(&mut app, "x", 1, json!(3), "ignored");
    task_for(&mut app, "t2", 1, json!(2), "working");
    assert!(has(&app.act("a", json!({"task":"t2","ask":2})), "check_target"));

    // Old news of another task is still late while the newer work is wanted.
    let mut app = App::working();
    app.typed("two");
    task_for(&mut app, "t2", 1, json!(2), "working");
    task_for(&mut app, "t3", 1, json!(1), "working");
    assert!(has(&app.act("a", json!({"task":"t2","ask":2})), "check_target"));
}

#[test]
fn listening_changes_only_the_bar() {
    let state = |effects: &[Value]| find(effects, "bar").map(|b| b["state"].as_str().unwrap().to_owned());
    let mut app = App::working();
    noise(&mut app);
    assert_eq!(state(&app.task(1, 1, "listening")).as_deref(), Some("listening"));
    assert_eq!(state(&task_for(&mut app, "x", 1, json!(2), "ignored")).as_deref(), Some("working"));
    // The task still works, so the person's own input is a takeover.
    let effects = app.send(json!({"event":"user_input","source":"mouse"}));
    assert_eq!(common::controls(&effects), [("takeover".into(), 1)]);

    // Steps that go on are what the person has to know about.
    let mut app = App::working();
    app.act("a", json!({}));
    noise(&mut app);
    assert_eq!(state(&task_for(&mut app, "t", 1, json!(2), "listening")), None);
    app.at(app.now + common::VOICE_HOLD_MS, json!({"event":"tick"}));
    app.seen("a", "Bar", json!({})); // from before the voice, so the app looks again
    app.seen("a", "Bar", json!({}));
    assert_eq!(state(&app.done("a")).as_deref(), Some("listening"));

    // Its title is shown, even after an earlier answer, and the answer comes back.
    let text = |effects: &[Value]| find(effects, "bar").map(|b| b["text"].as_str().unwrap().to_owned());
    let mut app = App::working();
    app.send(json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"An answer."}}));
    noise(&mut app);
    let heard = json!({"v":1,"epoch":1,"task":"t","rev":1,"ask":2,"state":"listening","title":"One moment"});
    assert_eq!(text(&app.send(json!({"event":"task","message":heard}))).as_deref(), Some("One moment"));
    assert_eq!(text(&task_for(&mut app, "x", 1, json!(2), "ignored")).as_deref(), Some("An answer."));

    // Neither a new name nor a higher version gets anywhere.
    let mut app = App::working();
    noise(&mut app);
    task_for(&mut app, "t2", 1, json!(2), "listening");
    task_for(&mut app, "t", 2, json!(2), "listening");
    assert!(results(&app.act("a", json!({}))).is_empty());
    assert_eq!(results(&app.act("b", json!({"task":"t2"}))), [ended("b", "stale", "unknown_task")]);
}

#[test]
fn a_number_that_was_lost_with_the_connection_is_sent_again() {
    let asked = |effects: &[Value]| -> Vec<u64> {
        let all = effects.iter().filter(|e| e["payload"]["event"] == "asked");
        all.map(|e| e["payload"]["ask"].as_u64().unwrap()).collect()
    };
    let down = json!({"event":"connection","up":false});
    let up = json!({"event":"connection","up":true});
    let mut app = App::new();
    app.typed("one");
    noise(&mut app);
    noise(&mut app);
    app.event("resume");
    task_for(&mut app, "x", 1, json!(2), "ignored");
    app.send(down.clone());
    app.send(json!({"event":"speech","state":"started"}));
    let effects = app.send(up.clone());
    // Typed text has its number with it, and 2 is settled. Each other one comes once, in order, after the hello.
    assert_eq!(asked(&effects), [3, 4, 5]);
    let at = |wanted: &str| effects.iter().position(|e| e["track"] == wanted).unwrap();
    assert!(at("maximus.hello") < at("maximus.control"));
    // The server then has its usual time to answer.
    assert!(!has(&effects, "capture") || find(&effects, "capture").unwrap()["on"] == true);
    app.event("stop");
    app.send(down);
    assert!(asked(&app.send(up)).is_empty());
}

#[test]
fn the_server_learns_where_the_pointer_already_was() {
    let told =
        |effects: &[Value]| effects.iter().find(|e| e["track"] == "maximus.pointer").map(|e| e["payload"].clone());
    let rest = json!({"event":"pointer","display":1,"x":512,"y":340.5});
    let mut app = App::new();
    app.now = 1_000;
    assert!(app.send(rest.clone()).iter().all(|e| e["effect"] == "epoch" || e["effect"] == "bar"));
    app.now = 9_000;
    let effects = app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(told(&effects).unwrap(), json!({"v":1,"epoch":1,"at":1_001,"display":1,"x":512,"y":340.5}));
    // While the screen is sent, the app tells the server itself.
    assert!(told(&app.send(json!({"event":"pointer","display":1,"x":600,"y":340}))).is_none());
    assert!(told(&app.typed("more")).is_none());
    // A new connection may lead to a server that does not know it.
    assert!(told(&app.send(json!({"event":"connection","up":false}))).is_none());
    assert_eq!(told(&app.send(json!({"event":"connection","up":true}))).unwrap()["x"], 600);

    // Nothing about it is sent when the screen goes off.
    let mut app = App::new();
    app.send(rest.clone());
    app.typed("this one");
    let effects = app.event("stop");
    assert!(screen_goes_off(&effects) && told(&effects).is_none());
    // The person asked to forget.
    let mut app = App::new();
    app.send(rest.clone());
    app.event("clear_memory");
    assert!(told(&app.typed("this one")).is_none());

    // A place that must not be known, or cannot be read, is forgotten.
    for hidden in [
        json!({"event":"pointer","display":1}),
        json!({"event":"pointer","display":1,"x":5}),
        json!({"event":"pointer","x":5,"y":5}),
        json!({"event":"pointer","display":1,"x":-1,"y":5}),
        json!({"event":"pointer","display":1,"x":5,"y":1000.5}),
        json!({"event":"pointer","display":1,"x":"5","y":5}),
    ] {
        let mut app = App::new();
        app.send(rest.clone());
        app.send(hidden.clone());
        assert!(told(&app.typed("this one")).is_none(), "{hidden}");
    }
}

/// The state and the text of the bar, if it changed.
fn bar(effects: &[Value]) -> Option<(String, String)> {
    let text = |bar: &Value, name: &str| bar[name].as_str().unwrap().to_owned();
    find(effects, "bar").map(|bar| (text(bar, "state"), text(bar, "text")))
}

#[test]
fn the_bar_shows_work_once_the_server_understood() {
    let mut app = App::working();
    noise(&mut app);
    assert_eq!(bar(&task_for(&mut app, "t", 1, json!(2), "listening")).unwrap().0, "listening");
    assert_eq!(bar(&task_for(&mut app, "t", 1, json!(2), "working")).unwrap().0, "working");
}

#[test]
fn a_finished_task_is_not_shown_as_work_while_a_newer_request_waits() {
    let mut app = App::working();
    app.typed("two");
    let effects = task_for(&mut app, "t", 1, json!(1), "done");
    assert_eq!(bar(&effects).unwrap().0, "idle");
    assert!(!has(&effects, "capture"));
    // So the person's own input is no takeover.
    assert!(common::controls(&app.send(json!({"event":"user_input","source":"mouse"}))).is_empty());
}

#[test]
fn stop_also_ends_the_advice_to_ask_again() {
    // Typed, without an answer. Then the server was silent for too long, which stays true after Stop.
    for (mut app, left) in [(App::new(), ""), (App::working(), "Maximus cannot reach its server")] {
        app.typed("two");
        app.task(1, 1, if left.is_empty() { "listening" } else { "working" });
        app.now += if left.is_empty() { 10_000 } else { 60_000 };
        assert!(bar(&app.event("tick")).unwrap().1.contains("ask again"));
        assert_eq!(bar(&app.event("stop")).unwrap().1, left);
        assert!(bar(&app.event("tick")).is_none());
    }
}

#[test]
fn a_finish_counts_when_its_words_are_lost() {
    // The text goes to the new server in full, but the start of the words does not.
    let mut app = App::new();
    app.send(json!({"event":"connection","up":false}));
    app.typed("one");
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"connection","up":true}));
    assert!(!has(&task_for(&mut app, "t", 1, json!(2), "done"), "capture"));
    let effects = app.send(json!({"event":"ready","message":{"v":1,"resumed":false}}));
    assert!(screen_goes_off(&effects));
}

#[test]
fn ignored_says_nothing_about_an_earlier_request() {
    let mut app = App::new();
    app.typed("please");
    noise(&mut app);
    let typed_at = 1;
    task_for(&mut app, "n", 1, json!(2), "ignored");
    assert!(!screen_goes_off(&app.at(typed_at + 9_999, json!({"event":"tick"}))));
    assert!(screen_goes_off(&app.at(typed_at + 10_000, json!({"event":"tick"}))));
}

#[test]
fn done_for_typed_text_settles_only_words_that_are_finished() {
    // 1 is finished, 2 is still being spoken, 3 is typed.
    let mut app = App::working();
    app.send(json!({"event":"speech","state":"started"}));
    app.typed("never mind");
    app.act("a", json!({"ask":1}));
    app.act("b", json!({"ask":2}));
    let effects = task_for(&mut app, "t", 1, json!(3), "done");
    let cancelled = |id| ended(id, "cancelled", "task_finished");
    assert_eq!(results(&effects), [cancelled("a"), cancelled("b")]);
    assert!(!screen_goes_off(&effects));
    assert_eq!(results(&app.act("c", json!({"ask":1}))), [ended("c", "stale", "old_request")]);
    // The rest of the sentence can still bring work, also under the same task.
    assert!(has(&app.act("d", json!({"ask":2})), "check_target"));
    // The step was planned after the news, so an older request that ends does not touch it.
    assert!(results(&task_for(&mut app, "t", 1, json!(1), "done")).is_empty());
    app.send(json!({"event":"speech","state":"ended"}));
    assert!(screen_goes_off(&task_for(&mut app, "t", 1, json!(2), "done")));
}

#[test]
fn a_step_under_way_for_spared_words_is_let_go() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.act("a", json!({"kind":"type","text":"x".repeat(20_000)}));
    app.seen("a", "Title", json!({"role":"text field"}));
    app.now += 400;
    app.event("tick");
    assert!(has(&app.seen("a", "Title", json!({"role":"text field"})), "perform"));
    app.typed("never mind");
    let effects = task_for(&mut app, "t", 1, json!(2), "failed");
    assert!(has(&effects, "release_all") && !screen_goes_off(&effects));
}

#[test]
fn a_finish_that_waits_survives_the_end_of_a_newer_request() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    task_for(&mut app, "t", 1, json!(1), "done");
    app.typed("and this");
    assert!(!screen_goes_off(&task_for(&mut app, "t", 1, json!(2), "done")));
    assert!(screen_goes_off(&app.send(json!({"event":"speech","state":"ended"}))));
}

#[test]
fn spared_words_are_not_settled_by_the_same_news_again() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app.typed("use blue");
    task_for(&mut app, "t", 1, json!(2), "done");
    app.act("a", json!({"ask":1,"clause_clear":true}));
    // Again while they speak, and again after that.
    assert!(results(&task_for(&mut app, "t", 1, json!(2), "done")).is_empty());
    app.send(json!({"event":"speech","state":"ended"}));
    let effects = task_for(&mut app, "t", 1, json!(2), "failed");
    assert!(results(&effects).is_empty() && !screen_goes_off(&effects));
    // The end of a newer request covers them, now that they are finished.
    app.typed("never mind");
    let effects = task_for(&mut app, "t", 1, json!(3), "done");
    assert_eq!(results(&effects), [ended("a", "cancelled", "task_finished")]);
    assert!(screen_goes_off(&effects));
}

#[test]
fn an_older_end_does_not_take_the_answer_of_newer_words() {
    let mut app = App::working();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    task_for(&mut app, "t", 1, json!(1), "done");
    app.send(json!({"event":"speech","state":"ended"}));
    app.now += 20_000;
    assert!(!screen_goes_off(&app.event("tick")));
}

#[test]
fn the_task_of_spared_words_goes_on_when_the_same_news_comes_again() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.typed("use blue");
    task_for(&mut app, "t", 1, json!(2), "done");
    app.send(json!({"event":"speech","state":"ended"}));
    task_for(&mut app, "t", 1, json!(1), "working");
    assert!(!has(&task_for(&mut app, "t", 1, json!(2), "done"), "bar"));
    // There is still work that the person can take over.
    let effects = app.send(json!({"event":"user_input","source":"mouse"}));
    assert_eq!(common::controls(&effects), [("takeover".into(), 1)]);
}

#[test]
fn the_same_news_does_not_take_the_answer_of_spared_words() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.typed("use blue");
    task_for(&mut app, "t", 1, json!(2), "done");
    task_for(&mut app, "t", 1, json!(1), "working");
    task_for(&mut app, "t", 1, json!(2), "done");
    app.send(json!({"event":"speech","state":"ended"}));
    app.now += 20_000;
    assert!(!screen_goes_off(&app.event("tick")));
}
