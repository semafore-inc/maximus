//! How long the screen may be sent while the server says nothing, whatever the person does or the room sounds like.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has, noise, screen_goes_off, task_for};
use maximus_core::Core;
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
    // The words are lost. New ones do not show the screen before the server answers them.
    assert!(!has(&app.send(json!({"event":"speech","state":"ended"})), "capture"));
    assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "capture"));
    assert!(screen_goes_on(&app.task(1, 1, "listening")));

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
        1 => Just(json!({"event":"stop"})),
        2 => any::<bool>().prop_map(|up| json!({"event":"connection","up":up})),
        2 => Just(json!({"event":"tick"})),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 1000, failure_persistence: None, ..ProptestConfig::default() })]

    /// However long it goes on: all the time that the screen was on counts, not only the last stretch.
    #[test]
    fn a_dead_server_never_gets_the_screen_for_longer_than_the_limit(
        moves in prop::collection::vec((done_by_the_person(), 0..12_000u64), 1..150),
        last_word in prop::sample::select(vec!["working", "asking", "listening"]),
        question in any::<bool>(),
    ) {
        let mut app = App::working();
        if question {
            common::asking(&mut app);
        }
        app.task(1, 1, last_word);
        // How long the screen was on since the server was heard, or since something was done on purpose.
        let mut screen = Screen { on: true, since: app.now, total: 0 };
        for (event, wait) in moves {
            // The app wakes the core when a limit is reached, as it asked for.
            let next = app.now + wait;
            for at in (app.now..next).step_by(500) {
                screen.follow(&tick(&mut app, at), at);
                prop_assert!(screen.total <= BOUND + 500, "on for {}", screen.total);
            }
            // A limit that is reached now ends the old request before the event opens a new one.
            screen.follow(&tick(&mut app, next), next);
            let on_purpose = event["event"] == "typed" || event["event"] == "resume";
            if on_purpose && !screen.on {
                screen.total = 0;
            }
            screen.follow(&app.at(next, event), next);
            prop_assert!(screen.total <= BOUND + 500, "on for {}", screen.total);
        }
    }
}

struct Screen {
    on: bool,
    since: u64,
    total: u64,
}

impl Screen {
    fn follow(&mut self, effects: &[Value], now: u64) {
        self.total += if self.on { now - self.since } else { 0 };
        self.since = now;
        self.on = effects.iter().rfind(|e| e["effect"] == "capture").map_or(self.on, |screen| screen["on"] == true);
    }
}

fn screen_goes_on(effects: &[Value]) -> bool {
    find(effects, "capture").is_some_and(|c| c["on"] == true)
}

fn says(effects: &[Value], text: &str) -> bool {
    find(effects, "bar").is_some_and(|bar| bar["text"] == text)
}

const GONE: &str = "Maximus cannot reach its server";

/// The server answered once, and then never again. The request is closed.
fn dead() -> App {
    let mut app = App::working();
    let heard = app.now;
    let effects = tick(&mut app, heard + 60_000);
    assert!(screen_goes_off(&effects) && says(&effects, "Maximus cannot reach its server. Please ask again"));
    app
}

#[test]
fn noise_after_a_silence_does_not_show_the_screen() {
    let mut app = dead();
    for n in 0..200 {
        let effects = app.send(json!({"event":"speech","state":"started"}));
        assert_eq!(common::controls(&effects), [("asked".into(), 1)], "the words still go to the server");
        assert!(n > 0 || says(&effects, GONE));
        assert!(!has(&effects, "capture"));
        app.now += 700;
        assert!(!has(&app.send(json!({"event":"speech","state":"ended"})), "capture"));
        app.now += [3_000, 4_000, 11_000, 61_000][n % 4];
        assert!(!has(&app.event("tick"), "capture"));
    }
    // Not even speech without an end.
    app.send(json!({"event":"speech","state":"started"}));
    app.now += 500_000;
    assert!(!has(&app.event("tick"), "capture"));
}

#[test]
fn spoken_words_have_their_own_time_after_a_silence() {
    let mut app = dead();
    noise(&mut app);
    let said = app.now;
    tick(&mut app, said + 9_998);
    assert!(screen_goes_on(&app.task(1, 1, "working")), "the answer came in time");
    let mut app = dead();
    noise(&mut app);
    let said = app.now;
    tick(&mut app, said + 10_000);
    assert!(!has(&app.task(1, 1, "working"), "capture"), "it is settled");
}

#[test]
fn short_noises_do_not_add_up_to_more_than_the_limit() {
    // Each one gets no answer, and the request closes before the next one.
    let (mut app, mut on) = (App::new(), 0);
    for _ in 0..100 {
        let shown = screen_goes_on(&app.send(json!({"event":"speech","state":"started"})));
        app.send(json!({"event":"speech","state":"ended"}));
        app.now += 10_000;
        app.event("tick");
        app.now += 1_000;
        on += u64::from(shown) * 10_000;
    }
    assert!((BOUND - 10_000..=BOUND).contains(&on), "on for {on}");
}

#[test]
fn only_an_answer_to_newer_words_brings_the_screen_back() {
    // Each of these proves that somebody is there to answer.
    for state in ["listening", "working", "asking"] {
        let mut app = dead();
        app.send(json!({"event":"speech","state":"started"}));
        let effects = app.task(1, 1, state);
        assert!(screen_goes_on(&effects) && !says(&effects, GONE), "{state}");
        // It has the usual time again.
        let heard = app.now;
        assert!(!has(&tick(&mut app, heard + BOUND - 1), "capture"));
        assert!(screen_goes_off(&tick(&mut app, heard + BOUND)));
    }
    let mut app = dead();
    app.send(json!({"event":"speech","state":"started"}));
    assert!(screen_goes_on(&app.act("a", json!({}))));
    // `ignored` ends these words, and shows the screen for the next ones.
    let mut app = dead();
    noise(&mut app);
    assert!(!has(&app.task(1, 1, "ignored"), "capture"));
    assert!(screen_goes_on(&app.send(json!({"event":"speech","state":"started"}))));

    // None of these does.
    let say = json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"Hello"}});
    let old = json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"state":"working"}});
    let end = json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"state":"done"}});
    let ready = |resumed: bool| json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":resumed}});
    let down = json!({"event":"connection","up":false});
    let up = json!({"event":"connection","up":true});
    for events in [vec![say], vec![old], vec![end], vec![down, up.clone(), ready(true)], vec![up, ready(false)]] {
        for after in [false, true] {
            let mut app = dead();
            if after {
                app.send(json!({"event":"speech","state":"started"}));
            }
            for event in &events {
                assert!(!has(&app.send(event.clone()), "capture"), "{event}");
            }
            assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "capture"), "{events:?}");
        }
    }
}

#[test]
fn stop_does_not_give_a_silent_server_more_time() {
    // Silent for so long that it is over, but the words were still being said.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.now += 65_000;
    assert!(screen_goes_off(&app.event("stop")));
    assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "capture"));
    // Not yet that long.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    let start = app.now;
    app.at(start + 50_000, json!({"event":"stop"}));
    let effects = app.send(json!({"event":"speech","state":"started"}));
    assert!(screen_goes_on(&effects));
    assert!(screen_goes_off(&tick(&mut app, start + BOUND + 1)));
}

#[test]
fn what_is_done_on_purpose_shows_the_screen_with_its_own_limit() {
    for event in [json!({"event":"typed","text":"hello?"}), json!({"event":"resume"})] {
        // Also while the person is speaking.
        for speaking in [false, true] {
            let mut app = dead();
            if speaking {
                app.send(json!({"event":"speech","state":"started"}));
            }
            assert!(screen_goes_on(&app.send(event.clone())));
            let start = app.now;
            assert!(!has(&tick(&mut app, start + 9_999), "capture"));
            // Nobody answered. The words that are still being said do not keep the screen on.
            let effects = tick(&mut app, start + 10_000);
            assert!(screen_goes_off(&effects));
            assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "capture"));
        }
        // More of it does not start the time again while the screen is on.
        let mut app = dead();
        app.send(event.clone());
        let start = app.now;
        for n in 1..8 {
            assert!(!has(&app.at(start + n * 9_000, event.clone()), "capture"));
        }
        assert!(screen_goes_off(&tick(&mut app, start + BOUND)));
    }
}

#[test]
fn an_answer_to_typed_text_ends_the_silence_for_speech_too() {
    let mut app = dead();
    app.typed("hello?");
    app.task(1, 1, "working");
    app.task(1, 1, "done");
    assert!(screen_goes_on(&app.send(json!({"event":"speech","state":"started"}))));
}

#[test]
fn text_that_waited_for_a_connection_shows_the_screen() {
    let mut app = dead();
    app.send(json!({"event":"connection","up":false}));
    app.typed("hello?");
    app.now += 20_000;
    assert!(screen_goes_on(&app.send(json!({"event":"connection","up":true}))));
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

#[test]
fn text_typed_without_a_connection_has_its_own_time() {
    // The server had been silent for nearly the whole limit when the connection was lost.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.now += 65_000;
    app.send(json!({"event":"connection","up":false}));
    app.typed("hello?");
    assert!(screen_goes_on(&app.send(json!({"event":"connection","up":true}))));
    let start = app.now;
    assert!(!has(&tick(&mut app, start + 9_999), "capture"));
    // Words that are only spoken without one get what was left.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.now += 65_000;
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"connection","up":true}));
    let start = app.now;
    assert!(screen_goes_off(&tick(&mut app, start + 5_000)));
}

#[test]
fn a_longer_limit_does_not_bring_an_unreachable_server_back() {
    let mut app = dead();
    app.send(json!({"event":"settings","settings":{"request_idle_ms":120_000}}));
    assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "capture"));
}

#[test]
fn words_that_go_on_after_ignored_end_like_a_silence() {
    // There is nothing left that the server could answer, and it is not asked for the screen without an end.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "ignored");
    app.now += 61_000;
    assert!(screen_goes_off(&app.send(json!({"event":"speech","state":"ended"}))));
    assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "capture"));
    assert!(screen_goes_on(&app.task(1, 1, "listening")));
}

#[test]
fn every_text_has_its_own_time_while_the_person_speaks_on() {
    let mut app = dead();
    app.send(json!({"event":"speech","state":"started"}));
    for n in 0..10 {
        assert!(screen_goes_on(&app.typed("hello?")), "{n}");
        let start = app.now;
        assert!(!has(&tick(&mut app, start + 9_999), "capture"), "{n}");
        assert!(screen_goes_off(&tick(&mut app, start + 10_000)), "{n}");
    }
}

#[test]
fn a_say_without_the_screen_is_no_sign_of_life() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    let start = app.now;
    app.at(start + 40_000, json!({"event":"speech","state":"ended"}));
    assert!(screen_goes_off(&tick(&mut app, start + 50_000)));
    app.send(json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"Hello"}}));
    assert!(screen_goes_on(&app.send(json!({"event":"speech","state":"started"}))));
    let start = app.now;
    assert!(!has(&tick(&mut app, start + 19_999), "capture"));
    assert!(screen_goes_off(&tick(&mut app, start + 20_000)));
}

/// The person speaks, without a pause between the words of two requests.
fn speaks(app: &mut App) -> Vec<Value> {
    app.send(json!({"event":"speech","state":"started"}))
}

#[test]
fn an_end_does_not_show_the_screen_for_words_that_began_before_it() {
    for state in ["ignored", "done", "failed"] {
        // For the words themselves, while they are still being said.
        let mut app = dead();
        speaks(&mut app);
        let effects = app.task(1, 1, state);
        assert!(!has(&effects, "capture"), "{state}");
        assert!(has(&effects, "bar") && !says(&effects, GONE), "the server is there: {state}");
        app.now += 50_000;
        assert!(!has(&app.event("tick"), "capture"));
        assert!(!has(&app.send(json!({"event":"speech","state":"ended"})), "capture"));
        assert!(screen_goes_on(&speaks(&mut app)), "{state}");

        // For words before them.
        let mut app = dead();
        speaks(&mut app);
        speaks(&mut app);
        assert!(!has(&task_for(&mut app, "t", 1, json!(2), state), "capture"), "{state}");
        assert!(screen_goes_on(&task_for(&mut app, "t", 1, json!(3), "listening")), "{state}");
    }
}

#[test]
fn an_answer_to_newer_words_shows_the_screen_for_older_ones() {
    let mut app = dead();
    speaks(&mut app);
    speaks(&mut app);
    assert!(screen_goes_on(&task_for(&mut app, "t", 1, json!(3), "listening")));
    // The older words are still open, and count as any others now.
    assert!(!has(&task_for(&mut app, "t", 1, json!(3), "ignored"), "capture"));
    // But not the other way round.
    let mut app = dead();
    speaks(&mut app);
    speaks(&mut app);
    assert!(screen_goes_on(&task_for(&mut app, "t", 1, json!(2), "listening")));
    assert!(screen_goes_off(&task_for(&mut app, "t", 1, json!(2), "ignored")));
}

#[test]
fn words_beside_typed_text_do_not_keep_the_screen_on() {
    for state in ["ignored", "done", "failed"] {
        let mut app = dead();
        speaks(&mut app);
        assert!(screen_goes_on(&app.typed("hello?")));
        assert!(screen_goes_off(&task_for(&mut app, "t", 1, json!(3), state)), "{state}");
        assert!(screen_goes_on(&task_for(&mut app, "t", 1, json!(2), "working")), "{state}");
    }
}

/// A server that is there, but leaves words open that do not show the screen, has as long as with the screen.
#[test]
fn words_that_do_not_show_the_screen_do_not_stay_open_for_ever() {
    let say = json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"Hello"}});
    let news = |state: &str, rev: u64| json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":rev,"ask":2,"state":state}});
    let wrong = json!({"event":"action","message":{"v":1,"epoch":1,"task":"other","rev":3,"ask":2,"id":"wrong",
        "frame":5,"display":1,"kind":"click","x":5,"y":5,"target":{}}});
    // The words are ignored, finished, finished for an older version, or got a step that was turned down.
    for event in [news("ignored", 3), news("done", 3), news("failed", 3), news("done", 1), wrong] {
        for with_say in [false, true] {
            let mut app = spoke_after_a_silence(Core::new("{}"));
            // They are still being said.
            speaks(&mut app);
            let event = replaced_ask(&event, 3);
            assert!(!has(&app.send(event.clone()), "capture"), "{event}");
            let mut heard = app.now;
            if with_say {
                app.now += 40_000;
                app.send(say.clone());
                heard = app.now;
            }
            tick(&mut app, heard + BOUND - 1);
            let effects = tick(&mut app, heard + BOUND);
            assert!(says(&effects, "Maximus cannot reach its server. Please ask again"), "{event} {effects:?}");
            // Much later, a step for them does nothing.
            app.now += 3_600_000;
            let effects = app.act("late", json!({"rev":4,"ask":3}));
            assert_eq!(common::results(&effects)[0].1, "stale", "{event}");
            assert!(!has(&effects, "capture") && !has(&effects, "check_target"));
            assert!(!has(&speaks(&mut app), "capture"), "the server counts as unreachable");
        }
    }
}

fn replaced_ask(event: &Value, ask: u64) -> Value {
    let mut event = event.clone();
    event["message"]["ask"] = json!(ask);
    event
}

#[test]
fn typed_text_gets_its_own_time_after_words_that_did_not_show_the_screen() {
    let mut app = dead();
    speaks(&mut app);
    app.task(1, 1, "ignored");
    app.now += 50_000;
    assert!(screen_goes_on(&app.typed("hello?")));
    let start = app.now;
    assert!(!has(&tick(&mut app, start + 9_999), "capture"));
    // Nobody answered it. The words are still being said, but they do not keep the screen on.
    assert!(screen_goes_off(&tick(&mut app, start + 10_000)));
}

/// Unreachable, with task `t` at version 3 and picture 5 from before the silence. The person has said something new.
fn spoke_after_a_silence(core: Core) -> App {
    let mut app = App::new();
    app.core = core;
    app.typed("please");
    app.task(1, 3, "working");
    app.send(json!({"event":"frame","frame":5,"display":1}));
    app.act("used", json!({"rev":2}));
    let heard = app.now;
    assert!(screen_goes_off(&tick(&mut app, heard + 70_000)));
    noise(&mut app);
    app
}

#[test]
fn only_an_accepted_action_shows_the_screen_again() {
    let turned_down = [
        json!({"task":"other"}),
        json!({"rev":2}),
        json!({"frame":6}),
        json!({"id":"used"}),
        json!({"kind":"explode"}),
        json!({"epoch":0}),
        json!({"ask":1}),
        json!({"ask":3}),
    ];
    for wrong in turned_down {
        let mut app = spoke_after_a_silence(Core::new("{}"));
        let extra = common::merged(json!({"rev":3}), &wrong);
        assert!(!has(&app.act("a", extra), "capture"), "{wrong}");
    }
    // Nothing is wrong with this one, but the core has no room for its name.
    let mut app = spoke_after_a_silence(Core::new("{}").with_name_limit(1));
    let effects = app.act("a", json!({"rev":3}));
    assert_eq!(common::results(&effects)[0].2, "too_many_actions");
    assert!(!has(&effects, "capture"));
    let mut app = spoke_after_a_silence(Core::new("{}"));
    assert!(screen_goes_on(&app.act("a", json!({"rev":3}))));
    // It has the usual time from here.
    let heard = app.now;
    assert!(!has(&tick(&mut app, heard + 59_999), "capture"));
    assert!(screen_goes_off(&tick(&mut app, heard + 60_000)));
}

#[test]
fn a_step_for_words_that_the_server_has_finished_does_not_show_the_screen() {
    let mut app = spoke_after_a_silence(Core::new("{}"));
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 3, "done");
    assert!(!has(&app.act("a", json!({"rev":3})), "capture"), "the end waits for the person");
    // A higher version says that the work goes on after all.
    assert!(screen_goes_on(&app.act("b", json!({"rev":4}))));
}
