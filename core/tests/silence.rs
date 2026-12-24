//! How long the screen may be sent while the server says nothing, whatever the person does or the room sounds like.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has, noise, screen_goes_off};
use proptest::prelude::*;
use serde_json::{Value, json};

/// `request_idle_ms` and `request_wait_ms` together.
const BOUND: u64 = 70_000;

fn tick(app: &mut App, at: u64) -> Vec<Value> {
    app.at(at, json!({"event":"tick"}))
}

#[test]
fn repeated_noise_does_not_hide_a_dead_server() {
    let mut app = App::working();
    let heard = app.now;
    let mut off = None;
    for n in 1..30 {
        for state in ["started", "ended"] {
            app.now = app.now.max(heard + n * 9_000);
            if off.is_none() && screen_goes_off(&app.send(json!({"event":"speech","state":state}))) {
                off = Some(app.now);
            }
        }
        if off.is_none() && screen_goes_off(&tick(&mut app, heard + n * 9_000 + 8_000)) {
            off = Some(app.now);
        }
    }
    assert!(off.is_some_and(|at| at <= heard + BOUND + 1_000), "{off:?}");
}

#[test]
fn speech_that_never_ends_does_not_keep_the_screen_on() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    let start = app.now;
    assert!(!has(&tick(&mut app, start + BOUND - 1), "capture"));
    assert!(screen_goes_off(&tick(&mut app, start + BOUND)));
    // The words are lost. Only new ones open a request again.
    assert!(!has(&app.send(json!({"event":"speech","state":"ended"})), "capture"));
    let effects = app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);

    // A server that listens keeps it open.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    for _ in 0..30 {
        app.now += 20_000;
        assert!(!has(&app.task(1, 1, "listening"), "capture"));
    }
}

#[test]
fn a_newer_request_still_gets_its_time_after_a_long_silence() {
    let mut app = App::working();
    let heard = app.now;
    app.at(heard + 55_000, json!({"event":"typed","text":"two"}));
    // The first one is over now, and the second one is not.
    assert!(!has(&tick(&mut app, heard + 60_000), "capture"));
    assert_eq!(app.act("a", json!({"ask":1}))[0]["payload"]["reason"], "old_request");
    app.task(1, 1, "working");
    assert!(has(&app.act("b", json!({})), "check_target"));
}

#[test]
fn an_answered_request_is_not_younger_than_it_is() {
    // It was answered while it was still being said, and the silence is over the limit before it is old enough.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    let heard = app.now;
    app.at(heard + 58_000, json!({"event":"speech","state":"ended"}));
    assert!(!has(&tick(&mut app, heard + 67_999), "capture"));
    assert!(screen_goes_off(&tick(&mut app, heard + 68_000)));
}

#[test]
fn the_core_asks_to_be_woken_at_every_limit() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    let heard = app.now;
    app.at(heard + 1_000, json!({"event":"speech","state":"started"}));
    assert!(screen_goes_off(&app.wait()));
    assert_eq!(app.now, heard + BOUND);

    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    let heard = app.now;
    app.at(heard + 58_000, json!({"event":"speech","state":"ended"}));
    assert!(screen_goes_off(&app.wait()));
    assert_eq!(app.now, heard + 68_000);
}

fn done_by_the_person() -> impl Strategy<Value = Value> {
    prop_oneof![
        6 => prop::sample::select(vec!["started", "ended", "partial"]).prop_map(|s| json!({"event":"speech","state":s})),
        1 => Just(json!({"event":"typed","text":"more"})),
        1 => Just(json!({"event":"resume"})),
        2 => Just(json!({"event":"user_input","source":"mouse"})),
        1 => Just(json!({"event":"frame","frame":1,"display":1})),
        2 => Just(json!({"event":"tick"})),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 1000, failure_persistence: None, ..ProptestConfig::default() })]

    #[test]
    fn a_dead_server_never_gets_the_screen_for_longer_than_the_limit(
        moves in prop::collection::vec((done_by_the_person(), 0..12_000u64), 1..60),
        last_word in prop::sample::select(vec!["working", "asking", "listening"]),
        question in any::<bool>(),
    ) {
        let mut app = App::working();
        if question {
            common::asking(&mut app);
        }
        app.task(1, 1, last_word);
        // When the screen went on, or the server was heard last.
        let mut since = Some(app.now);
        for (event, wait) in moves {
            // The app wakes the core when a limit is reached, as it asked for.
            let next = app.now + wait;
            for at in (app.now..next).step_by(500) {
                follow(&tick(&mut app, at), at, &mut since);
                prop_assert!(since.is_none_or(|start| at < start + BOUND + 500), "still on after {:?}", since);
            }
            // A limit that is reached now ends the old request before the event opens a new one.
            follow(&tick(&mut app, next), next, &mut since);
            let effects = app.at(next, event);
            follow(&effects, next, &mut since);
        }
    }
}

fn follow(effects: &[Value], now: u64, since: &mut Option<u64>) {
    for screen in effects.iter().filter(|e| e["effect"] == "capture") {
        *since = (screen["on"] == true).then_some(now);
    }
}

#[test]
fn noise_after_the_limit_opens_a_new_request_with_its_own_limit() {
    let mut app = App::working();
    let heard = app.now;
    assert!(screen_goes_off(&tick(&mut app, heard + 60_000)));
    noise(&mut app);
    let start = app.now;
    assert!(!has(&tick(&mut app, start + 9_999), "capture"));
    assert!(screen_goes_off(&tick(&mut app, start + 10_000)));
}

#[test]
fn a_connection_that_comes_and_goes_does_not_keep_the_screen_on() {
    for typed in [true, false] {
        let mut app = App::new();
        app.send(json!({"event":"connection","up":true}));
        if typed {
            app.typed("please");
        } else {
            app.send(json!({"event":"speech","state":"started"}));
        }
        let (mut on, mut told) = (0, false);
        for _ in 0..60 {
            for second in 1..=8 {
                let effects = app.at(app.now + 1_000, json!({"event":"tick"}));
                told |=
                    effects.iter().any(|e| e["effect"] == "bar" && e["text"].as_str().unwrap().contains("ask again"));
                on += u64::from(!told);
                assert!(on <= 72, "on for {on} seconds, {second}");
            }
            app.send(json!({"event":"connection","up":false}));
            app.at(app.now + 1_000, json!({"event":"connection","up":true}));
        }
        assert!(told, "the person was not told");
    }
}

#[test]
fn the_person_is_told_when_their_words_got_no_answer() {
    let told = |effects: &[Value]| {
        find(effects, "bar")
            .is_some_and(|bar| bar["state"] == "idle" && bar["text"].as_str().unwrap().contains("ask again"))
    };
    // Typed, and the server never answered.
    let mut app = App::new();
    app.typed("please");
    assert!(told(&app.wait()));
    assert!(!told(&app.typed("again")));

    // The server went silent long before, so the new words had only a second.
    let mut app = App::working();
    let heard = app.now;
    app.at(heard + 59_000, json!({"event":"speech","state":"started"}));
    app.at(heard + 69_000, json!({"event":"typed","text":"real"}));
    assert!(told(&tick(&mut app, heard + 70_000)));

    // A noise that nobody answered is not worth a word.
    let mut app = App::new();
    noise(&mut app);
    let effects = app.wait();
    assert!(screen_goes_off(&effects) && !told(&effects));
}
