//! The live view: when the screen is sent without a request, and everything that must stop it.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, controls, find, has, names, noise, results, screen_goes_off};
use maximus_core::Core;
use proptest::prelude::*;
use serde_json::{Value, json};

/// `live_wait_ms`.
const WAIT: u64 = 15_000;
/// `request_idle_ms` and `request_wait_ms` together.
const BOUND: u64 = 70_000;

fn ready(app: &mut App) -> Vec<Value> {
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true,"live":true}}))
}

/// The person chose the live view, and it runs.
fn live() -> App {
    let mut app = App::new();
    app.core = Core::new(r#"{"view":"live"}"#);
    app.send(json!({"event":"screen","paused":false,"available":true}));
    app.send(json!({"event":"connection","up":true,"to":"example.com"}));
    assert!(is_live(&ready(&mut app)));
    app
}

fn is_live(effects: &[Value]) -> bool {
    find(effects, "capture").is_some_and(|c| c["on"] == true && c["view"] == "live")
}

fn frame(app: &mut App, number: u64) -> Vec<Value> {
    app.send(json!({"event":"frame","frame":number,"display":1}))
}

fn seen(app: &mut App, number: u64) -> Vec<Value> {
    app.send(json!({"event":"seen","message":{"v":1,"epoch":1,"frame":number}}))
}

fn tick(app: &mut App, at: u64) -> Vec<Value> {
    app.at(at, json!({"event":"tick"}))
}

fn screen(app: &mut App, name: &str, value: Value) -> Vec<Value> {
    app.send(json!({"event":"screen",name:value}))
}

/// It stopped at this moment and not before, if nothing comes.
fn stops_at(app: &mut App, at: u64) {
    assert!(!has(&tick(app, at - 1), "capture"), "too early");
    let effects = tick(app, at);
    assert!(screen_goes_off(&effects) && find(&effects, "capture").unwrap()["why"] == "silent", "{effects:?}");
}

#[test]
fn an_older_picture_counts_for_its_own_age_only() {
    let mut app = live();
    frame(&mut app, 1);
    app.now += 5_000;
    frame(&mut app, 2);
    let second = app.now;
    app.now += 5_000;
    // The server is still at the first one, so it has been behind since the second.
    seen(&mut app, 1);
    // Saying so again does not make it any faster.
    app.now += 5_000;
    seen(&mut app, 1);
    seen(&mut app, 0);
    stops_at(&mut app, second + WAIT);
}

#[test]
fn a_still_screen_needs_confirming_too() {
    let mut app = live();
    frame(&mut app, 1);
    for _ in 0..5 {
        app.now += WAIT - 1_000;
        assert!(!has(&seen(&mut app, 1), "capture"));
    }
    let last = app.now;
    stops_at(&mut app, last + WAIT);
}

#[test]
fn nothing_but_a_confirmed_picture_gives_more_time() {
    let mut app = live();
    let start = app.now;
    frame(&mut app, 1);
    app.now += 9_000;
    app.send(json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"Hello"}}));
    seen(&mut app, 2);
    app.send(json!({"event":"seen","message":{"v":1,"epoch":2,"frame":1}}));
    app.send(json!({"event":"seen","message":{"epoch":1,"frame":1}}));
    app.send(json!({"event":"seen","message":{"v":1,"epoch":1,"frame":"1"}}));
    app.send(json!({"event":"settings","settings":{"view":"live"}}));
    ready(&mut app);
    stops_at(&mut app, start + WAIT);
}

/// Neither a new connection, a pause nor another choice starts the time again.
#[test]
fn the_time_goes_on_after_an_interruption() {
    type Step = fn(&mut App) -> Vec<Value>;
    let interruptions: [(Step, Step); 4] = [
        (
            |app| app.send(json!({"event":"connection","up":false})),
            |app| {
                app.send(json!({"event":"connection","up":true}));
                ready(app)
            },
        ),
        (|app| screen(app, "paused", json!(true)), |app| screen(app, "paused", json!(false))),
        (|app| screen(app, "available", json!(false)), |app| screen(app, "available", json!(true))),
        (
            |app| app.send(json!({"event":"settings","settings":{"view":"request"}})),
            |app| app.send(json!({"event":"settings","settings":{"view":"live"}})),
        ),
    ];
    for (stop, start) in interruptions {
        let mut app = live();
        let began = app.now;
        frame(&mut app, 1);
        app.now = began + 9_999;
        assert!(screen_goes_off(&stop(&mut app)));
        app.now += 3_600_000;
        assert!(is_live(&start(&mut app)));
        let again = app.now;
        // An old picture does not count any more either, unless the server could still see it.
        stops_at(&mut app, again + WAIT - 10_000);
    }
}

#[test]
fn a_silent_server_gets_no_more_for_a_noise_once_the_live_view_stopped() {
    let mut app = live();
    app.wait();
    app.send(json!({"event":"speech","state":"started"}));
    app.now += 5_000;
    assert!(!has(&app.event("tick"), "capture"));
    app.send(json!({"event":"speech","state":"ended"}));
    // Text is no noise. The server gets the usual time for it, and the live view waits for an answer.
    let effects = app.typed("hello?");
    let told = find(&effects, "capture").unwrap();
    assert_eq!((&told["view"], &told["why"]), (&json!("request"), &json!("silent")));
    assert!(is_live(&app.task(1, 1, "listening")));
    let answered = app.now;
    // It has its full time again. The typed text ran out of its own before that.
    stops_at(&mut app, answered + WAIT);
}

#[test]
fn during_a_request_both_times_count() {
    let mut app = live();
    let start = app.now;
    app.typed("please");
    app.task(1, 1, "working");
    // The server confirms nothing, but goes on with the work.
    app.at(start + WAIT - 1, json!({"event":"tick"}));
    let effects = tick(&mut app, start + WAIT);
    let told = find(&effects, "capture").unwrap();
    assert_eq!((&told["on"], &told["view"]), (&json!(true), &json!("request")), "the request goes on");
    assert!(!has(&effects, "bar"), "it still has its time to answer the request");
    // It is there, so it can have the live view again with its next word.
    assert!(is_live(&app.task(1, 1, "working")));
    app.now += WAIT;
    app.event("tick");
    let effects = app.task(1, 1, "done");
    assert!(screen_goes_off(&effects), "{effects:?}");
    // It is not unreachable, so words show the screen as usual.
    assert!(has(&app.send(json!({"event":"speech","state":"started"})), "capture"));
}

#[test]
fn a_step_that_counts_brings_it_back_and_another_does_not() {
    let mut app = App::new();
    app.core = Core::new(r#"{"view":"live"}"#);
    app.send(json!({"event":"screen","paused":false,"available":true}));
    app.typed("please");
    app.task(1, 1, "working");
    app.send(json!({"event":"connection","up":true}));
    ready(&mut app);
    let heard = app.now;
    app.at(heard + WAIT, json!({"event":"tick"}));
    frame(&mut app, 7);
    for wrong in [json!({"rev":0}), json!({"task":"u"}), json!({"frame":8}), json!({"epoch":2}), json!({"kind":"odd"})]
    {
        assert!(!has(&app.act(&format!("no {wrong}"), common::merged(json!({"frame":7}), &wrong)), "capture"));
    }
    assert!(is_live(&app.act("yes", json!({"frame":7}))));
}

#[test]
fn an_end_does_not_bring_it_back() {
    for state in ["done", "failed", "ignored"] {
        let mut app = live();
        app.wait();
        app.typed("please");
        let effects = app.task(1, 1, state);
        assert!(screen_goes_off(&effects), "{state} {effects:?}");
        noise(&mut app);
        assert!(is_live(&app.task(1, 1, "listening")));
    }
}

#[test]
fn what_cannot_be_understood_counts_as_away() {
    for (name, odd) in
        [("paused", json!(null)), ("paused", json!("no")), ("available", json!(null)), ("available", json!(1))]
    {
        let mut app = live();
        assert!(screen_goes_off(&screen(&mut app, name, odd)));
    }
    let mut app = live();
    assert!(!has(&app.event("screen"), "capture"));
}

/// A locked screen takes the question and the waiting steps away, and what was asked does not come back.
#[test]
fn nothing_waits_behind_a_locked_screen() {
    let mut app = App::working();
    let shown = common::asking(&mut app);
    app.act("b", json!({}));
    let effects = screen(&mut app, "available", json!(false));
    assert!(has(&effects, "approval_hide") && screen_goes_off(&effects));
    let ended: Vec<_> = results(&effects).into_iter().map(|(id, status, _)| (id, status)).collect();
    assert_eq!(ended, [("a".into(), "cancelled".into()), ("b".into(), "cancelled".into())]);
    assert!(!has(&app.answer(&shown, true), "check_target"));
    let effects = screen(&mut app, "available", json!(true));
    assert!(!has(&effects, "capture") && !has(&effects, "check_target"));
    assert_eq!(results(&app.act("c", json!({})))[0].1, "stale");
}

/// An `ask` that was made during a pause is over when the screen is locked as well.
#[test]
fn a_second_reason_to_look_away_settles_again() {
    let mut app = App::new();
    screen(&mut app, "paused", json!(true));
    app.typed("please");
    screen(&mut app, "available", json!(false));
    screen(&mut app, "available", json!(true));
    assert!(!has(&screen(&mut app, "paused", json!(false)), "capture"));

    // Without that, the pause was all that kept it from the screen.
    screen(&mut app, "paused", json!(true));
    app.typed("please");
    assert!(has(&screen(&mut app, "paused", json!(false)), "capture"));
}

/// A request made during a pause does not stay open for longer than any other.
#[test]
fn a_request_runs_out_during_a_pause() {
    let mut app = live();
    screen(&mut app, "paused", json!(true));
    app.typed("please");
    app.task(1, 1, "working");
    app.wait();
    let effects = screen(&mut app, "paused", json!(false));
    assert!(!has(&effects, "capture") || find(&effects, "capture").unwrap()["on"] == false, "{effects:?}");
    assert_eq!(results(&app.act("a", json!({})))[0].2, "no_request");
}

#[test]
fn stop_is_as_quick_with_the_live_view() {
    let mut app = live();
    frame(&mut app, 1);
    app.typed("please");
    app.task(1, 1, "working");
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    let effects = app.event("stop");
    assert_eq!(names(&effects)[0], "release_all");
    assert!(controls(&effects).contains(&("stop".into(), 2)));
    assert_eq!(results(&effects)[0].1, "unknown");
    assert!(!has(&effects, "capture"));
}

#[test]
fn the_app_is_told_where_the_pictures_go() {
    let mut app = live();
    let effects = app.send(json!({"event":"connection","up":true,"to":"x".repeat(5_000)}));
    assert!(find(&effects, "capture").unwrap().get("to").is_none(), "nothing goes there yet");
    let effects = ready(&mut app);
    let told = find(&effects, "capture").unwrap();
    let place = told["to"].as_str().unwrap();
    assert!(place.len() < 1_000 && told["text"].as_str().unwrap().contains(place));

    // Without a name, there are still words to show.
    app.send(json!({"event":"connection","up":true,"to":" "}));
    let effects = ready(&mut app);
    let told = find(&effects, "capture").unwrap();
    assert!(told.get("to").is_none() && told["text"].as_str().unwrap().contains("server"));
}

/// More pictures than the core remembers: the server gets no credit for one that is forgotten.
#[test]
fn a_flood_of_pictures_does_no_harm() {
    let mut app = live();
    let start = app.now;
    for number in 1..6_000 {
        app.at(start + number, json!({"event":"frame","frame":number,"display":1}));
    }
    app.at(start + 14_000, json!({"event":"seen","message":{"v":1,"epoch":1,"frame":5}}));
    stops_at(&mut app, start + WAIT);
}

/// Until the app has said both, the screen could be locked, or paused since the last time.
#[test]
fn a_new_core_waits_to_hear_about_the_screen() {
    for first in ["paused", "available"] {
        let mut app = App::new();
        app.core = Core::new(r#"{"view":"live"}"#);
        app.send(json!({"event":"connection","up":true}));
        assert!(!is_live(&ready(&mut app)));
        let (second, value) = if first == "paused" { ("available", true) } else { ("paused", false) };
        assert!(!is_live(&screen(&mut app, first, json!(!value))));
        assert!(is_live(&screen(&mut app, second, json!(value))));
    }
}

#[test]
fn a_server_that_confirms_in_time_keeps_the_shortest_wait() {
    let mut app = live();
    app.send(json!({"event":"settings","settings":{"live_wait_ms":1}}));
    for number in 1..50 {
        frame(&mut app, number);
        app.now += 5_000;
        assert!(!has(&seen(&mut app, number), "capture"));
    }
}

/// Its number says nothing about what the server gets now.
#[test]
fn a_picture_from_before_a_pause_confirms_nothing() {
    let mut app = live();
    let start = app.now;
    frame(&mut app, 1);
    app.now = start + 9_999;
    screen(&mut app, "paused", json!(true));
    screen(&mut app, "paused", json!(false));
    let again = app.now;
    seen(&mut app, 1);
    stops_at(&mut app, again + WAIT - 10_000);
}

#[test]
fn a_number_that_was_not_reported_changes_nothing() {
    let mut app = live();
    frame(&mut app, 1);
    seen(&mut app, 9);
    app.now += 8_000;
    frame(&mut app, 2);
    let second = app.now;
    app.now += 1_000;
    seen(&mut app, 1);
    stops_at(&mut app, second + WAIT);
}

#[test]
fn what_the_server_wants_holds_for_its_connection() {
    let rate = |effects: &[Value]| find(effects, "capture").map(|c| c["rate"].clone());
    let mut app = live();
    let wish = json!({"event":"seen","message":{"v":1,"epoch":1,"rate":3}});
    assert_eq!(rate(&app.send(wish)), Some(json!(3)));
    // The same server says hello again, without a new wish. It is told about the pictures again.
    let effects = ready(&mut app);
    assert!(!has(&effects, "capture"));
    assert!(effects.iter().any(|e| e["track"] == "maximus.view" && e["payload"]["view"] == "live"));
    app.send(json!({"event":"connection","up":true}));
    assert_eq!(rate(&ready(&mut app)), Some(json!(10)));
}

/// The computer slept, so no tick came in time.
#[test]
fn a_late_connection_does_not_hide_the_silence() {
    let mut app = live();
    app.now += WAIT;
    app.send(json!({"event":"connection","up":true}));
    // The server is known to be away before it says anything new.
    assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "capture"));
}

/// The pictures were on already, but not for this.
#[test]
fn typed_text_gets_its_full_time_during_the_live_view() {
    let mut app = live();
    frame(&mut app, 1);
    for _ in 0..5 {
        noise(&mut app);
        app.now += 10_500;
        assert!(!has(&seen(&mut app, 1), "capture"));
    }
    app.typed("please");
    app.now += 10_500;
    // Together that would be a silence of a minute.
    assert!(!has(&seen(&mut app, 1), "capture"));
}

/// It was the person who ended it, so nothing went wrong.
#[test]
fn a_pause_does_not_say_that_something_failed() {
    let mut app = live();
    app.typed("please");
    app.task(1, 1, "working");
    let effects = screen(&mut app, "paused", json!(true));
    let bar = find(&effects, "bar").unwrap();
    assert_eq!((&bar["state"], &bar["text"]), (&json!("idle"), &json!("")));
}

fn from_a_dead_server() -> impl Strategy<Value = Value> {
    let flag = || prop::sample::select(vec![json!(true), json!(false)]);
    prop_oneof![
        6 => prop::sample::select(vec!["started", "ended"]).prop_map(|s| json!({"event":"speech","state":s})),
        3 => prop::bool::weighted(0.8).prop_map(|up| json!({"event":"connection","up":up})),
        // Somebody answers for it at the start of each connection, but never again.
        4 => Just(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true,"live":true}})),
        1 => (flag(), prop::sample::select(vec!["paused", "available"])).prop_map(|(on, name)| json!({"event":"screen",name:on})),
        1 => prop::sample::select(vec!["live", "request"]).prop_map(|v| json!({"event":"settings","settings":{"view":v}})),
        4 => (0..50u64).prop_map(|n| json!({"event":"frame","frame":n,"display":1})),
        1 => Just(json!({"event":"stop"})),
        1 => Just(json!({"event":"clear_memory"})),
        2 => Just(json!({"event":"user_input","source":"mouse"})),
        3 => Just(json!({"event":"tick"})),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 1000, failure_persistence: None, ..ProptestConfig::default() })]

    /// Without text or `resume`, a server that says nothing gets pictures for both times together and never again.
    #[test]
    fn the_dead_get_no_more_than_both_times(
        moves in prop::collection::vec((from_a_dead_server(), 0..12_000u64), 1..120)
    ) {
        let mut app = live();
        let (mut on, mut last, mut total) = (true, app.now, 0);
        for (event, wait) in moves {
            // The app ticks when it was asked to, so the core is never late.
            for at in (app.now..app.now + wait).step_by(500).skip(1) {
                let effects = tick(&mut app, at);
                total += if on { at - last } else { 0 };
                last = at;
                on = find(&effects, "capture").map_or(on, |c| c["on"] == true);
            }
            let effects = app.send(event);
            total += if on { app.now - last } else { 0 };
            last = app.now;
            on = find(&effects, "capture").map_or(on, |c| c["on"] == true);
        }
        prop_assert!(total <= WAIT + BOUND + 1_000, "the screen was sent for {} ms", total);
    }
}
