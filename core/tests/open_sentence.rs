//! While the person is still saying a sentence, only steps from it run that change nothing. The control that is really
//! there decides which, and never what the server calls it. The others wait for the end of the sentence.

#![allow(clippy::arithmetic_side_effects)]

mod common;

use std::path::Path;

use common::{App, ended, has, results};
use serde_json::{Value, json};

const EDIT_WAIT: u64 = 400;
const LIMIT: u64 = 10_000;

fn early() -> Value {
    json!({"from_partial":true,"clause_clear":true,"target":{"label":"Downloads","role":"row"}})
}

/// The person is saying something, and the server already works on it.
fn speaking() -> App {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.task(1, 1, "working");
    app
}

fn tick(app: &mut App, at: u64) -> Vec<Value> {
    app.at(at, json!({"event":"tick"}))
}

/// Lets time pass in small steps, with an app that reads every control at once. Returns all effects.
fn pass(app: &mut App, until: u64, control: &Value) -> Vec<Value> {
    let mut all = Vec::new();
    while app.now < until {
        let at = (app.now + 50).min(until);
        let effects = tick(app, at);
        if has(&effects, "check_target") {
            all.extend(app.at(at, seen(app, control)));
        }
        all.extend(effects);
    }
    all
}

fn seen(app: &App, control: &Value) -> Value {
    let base = json!({"event":"target_checked","id":"a","check":app.check,"found":true,"label":"Bold",
        "element":"one","role":"button","secure":false,"app":"Numbers"});
    common::merged(base, control)
}

fn read(app: &mut App, control: &Value) -> Vec<Value> {
    let event = seen(app, control);
    app.send(event)
}

#[test]
fn an_edit_waits_for_the_end_of_its_sentence_whatever_the_server_calls_it() {
    let mut app = speaking();
    assert!(has(&app.act("a", early()), "check_target"));
    let button = json!({"role":"button"});
    assert!(!has(&read(&mut app, &button), "perform"));
    let later = app.now + 5_000;
    let effects = pass(&mut app, later, &button);
    assert!(!has(&effects, "perform") && results(&effects).is_empty());

    // The last words may be a correction, and need a moment to get to the server.
    let effects = app.send(json!({"event":"speech","state":"ended"}));
    let over = app.now;
    assert!(has(&effects, "check_target"));
    assert!(!has(&read(&mut app, &button), "perform"));
    assert!(!has(&tick(&mut app, over + EDIT_WAIT - 1), "check_target"));
    assert!(has(&tick(&mut app, over + EDIT_WAIT), "check_target"));
    assert!(has(&read(&mut app, &button), "perform"));
}

#[test]
fn a_correction_in_the_same_sentence_takes_it_back() {
    let mut app = speaking();
    app.act("a", early());
    read(&mut app, &json!({}));
    assert_eq!(results(&app.task(1, 2, "working")), [ended("a", "cancelled", "request_changed")]);
    app.send(json!({"event":"speech","state":"ended"}));
    let later = app.now + 2_000;
    assert!(!has(&pass(&mut app, later, &json!({})), "perform"));
}

#[test]
fn it_goes_back_to_the_server_if_the_sentence_does_not_end() {
    let mut app = speaking();
    app.act("a", early());
    let came = app.now;
    app.act("b", json!({"kind":"type","text":"x"}));
    read(&mut app, &json!({}));
    assert!(results(&pass(&mut app, came + LIMIT - 1, &json!({}))).is_empty());
    let effects = pass(&mut app, came + LIMIT, &json!({}));
    assert_eq!(
        results(&effects),
        [ended("a", "stale", "unfinished_speech"), ended("b", "cancelled", "earlier_step_did_not_finish")]
    );
    assert!(!has(&effects, "perform"));
}

#[test]
fn it_wakes_up_for_that_by_itself() {
    let mut app = speaking();
    let mut all = app.act("a", early());
    let came = app.now;
    all.extend(read(&mut app, &json!({})));
    let wakes = |all: &[Value], now: u64| all.iter().filter_map(|e| e["at_ms"].as_u64()).filter(|at| *at > now).min();
    while let Some(at) = wakes(&all, app.now).filter(|at| *at <= came + LIMIT) {
        let effects = tick(&mut app, at);
        if has(&effects, "check_target") {
            all.extend(read(&mut app, &json!({})));
        }
        all.extend(effects);
    }
    assert_eq!(results(&all), [ended("a", "stale", "unfinished_speech")]);
}

#[test]
fn a_sentence_that_breaks_off_lets_nothing_out() {
    let mut app = speaking();
    app.act("a", early());
    read(&mut app, &json!({}));
    let effects = app.send(json!({"event":"speech","state":"ended","cut":true}));
    assert!(has(&effects, "check_target"));
    assert_eq!(results(&read(&mut app, &json!({}))), [ended("a", "stale", "unfinished_speech")]);
}

#[test]
fn a_noise_that_breaks_off_too_does_not_hide_that() {
    let mut app = speaking();
    app.act("a", early());
    read(&mut app, &json!({}));
    // The person is busy with the mouse meanwhile, so nothing is decided.
    app.send(json!({"event":"user_input","source":"mouse"}));
    for state in [json!({"state":"ended","cut":true}), json!({"state":"started"}), json!({"state":"ended","cut":true})]
    {
        app.send(common::merged(json!({"event":"speech"}), &state));
    }
    let later = app.now + 5_000;
    let effects = pass(&mut app, later, &json!({}));
    assert_eq!(results(&effects), [ended("a", "stale", "unfinished_speech")]);
    assert!(!has(&effects, "perform"));
}

/// The server tells it a moment after the speech is over.
#[test]
fn a_missing_end_that_is_noticed_late_still_counts() {
    for is_cut in [true, false] {
        let mut app = speaking();
        app.act("a", early());
        read(&mut app, &json!({}));
        app.send(json!({"event":"speech","state":"ended"}));
        let over = app.now;
        read(&mut app, &json!({}));
        tick(&mut app, over + EDIT_WAIT - 100);
        app.send(json!({"event":"speech","state":"complete","cut":is_cut}));
        let effects = pass(&mut app, over + EDIT_WAIT, &json!({}));
        assert_eq!(has(&effects, "perform"), !is_cut);
        assert_eq!(results(&effects).len(), usize::from(is_cut));
    }
}

/// The app hears a silence before the server has understood the last words. They may be "no, don't".
#[test]
fn an_end_that_nobody_has_understood_yet_is_no_end() {
    for is_cut in [true, false] {
        let mut app = speaking();
        app.act("a", early());
        read(&mut app, &json!({}));
        app.send(json!({"event":"speech","state":"ended","unsure":true}));
        let over = app.now;
        assert!(!has(&pass(&mut app, over + 3_000, &json!({})), "perform"));
        let mut effects = app.send(json!({"event":"speech","state":"complete","cut":is_cut}));
        effects.extend(read(&mut app, &json!({})));
        // The server has understood it at this moment, and may take the step back.
        assert!(!has(&effects, "perform"));
        effects.extend(pass(&mut app, over + 3_000 + EDIT_WAIT + 50, &json!({})));
        assert_eq!(has(&effects, "perform"), !is_cut);
        assert_eq!(results(&effects).len(), usize::from(is_cut));
    }
}

#[test]
fn it_goes_back_if_nobody_ever_says_how_the_sentence_ended() {
    let mut app = speaking();
    app.act("a", early());
    let came = app.now;
    read(&mut app, &json!({}));
    app.send(json!({"event":"speech","state":"ended","unsure":true}));
    let effects = pass(&mut app, came + LIMIT, &json!({}));
    assert_eq!(results(&effects), [ended("a", "stale", "unfinished_speech")]);
    assert!(!has(&effects, "perform"));
}

/// The news about the first sentence comes when the second is over, and is taken for news about that one.
#[test]
fn late_news_about_another_sentence_lets_nothing_out() {
    let mut app = speaking();
    app.act("a", early());
    read(&mut app, &json!({}));
    for state in [
        json!({"state":"ended","unsure":true}),
        json!({"state":"started"}),
        json!({"state":"ended","unsure":true}),
        json!({"state":"complete","cut":true}),
    ] {
        app.send(common::merged(json!({"event":"speech"}), &state));
    }
    let later = app.now + LIMIT + 5_000;
    assert!(!has(&pass(&mut app, later, &json!({})), "perform"));
}

#[test]
fn a_noise_that_broke_off_does_not_send_back_what_is_still_being_said() {
    let mut app = speaking();
    for state in [json!({"state":"ended","cut":true}), json!({"state":"started"})] {
        app.send(common::merged(json!({"event":"speech"}), &state));
    }
    app.act("a", common::merged(early(), &json!({"ask":2})));
    let mut effects = read(&mut app, &json!({}));
    let later = app.now + 2_000;
    effects.extend(pass(&mut app, later, &json!({})));
    assert!(results(&effects).is_empty() && !has(&effects, "perform"));
    app.send(json!({"event":"speech","state":"ended"}));
    let later = app.now + EDIT_WAIT + 50;
    read(&mut app, &json!({}));
    assert!(has(&pass(&mut app, later, &json!({})), "perform"));
}

#[test]
fn a_whole_sentence_after_one_that_broke_off_counts_for_itself() {
    let mut app = speaking();
    for state in [json!({"state":"ended","cut":true}), json!({"state":"started"}), json!({"state":"ended"})] {
        app.send(common::merged(json!({"event":"speech"}), &state));
    }
    app.act("a", common::merged(early(), &json!({"ask":2})));
    let came = app.now;
    read(&mut app, &json!({}));
    assert!(has(&pass(&mut app, came + EDIT_WAIT, &json!({})), "perform"));
}

#[test]
fn new_speech_ends_the_sentence_before_it_and_holds_the_step_on_its_own() {
    let mut app = speaking();
    app.act("a", early());
    read(&mut app, &json!({}));
    app.send(json!({"event":"speech","state":"started"}));
    let began = app.now;
    let effects = pass(&mut app, began + common::VOICE_HOLD_MS - 1, &json!({}));
    assert!(!has(&effects, "perform"));
    assert!(has(&pass(&mut app, began + common::VOICE_HOLD_MS + 50, &json!({})), "perform"));
}

#[test]
fn what_only_moves_around_runs_at_once() {
    for role in ["row", "tab", "cell", "text field", "pop up button", "menu bar item"] {
        let mut app = speaking();
        // What the server calls it does not make it wait either.
        app.act("a", json!({"from_partial":true,"clause_clear":true,"target":{"label":"Bold","role":"button"}}));
        assert!(has(&read(&mut app, &json!({"role":role})), "perform"), "{role}");
    }
    let mut app = speaking();
    app.act("a", json!({"kind":"scroll","dx":0,"dy":50,"from_partial":true,"clause_clear":true}));
    assert!(has(&read(&mut app, &json!({"role":"web area"})), "perform"));
    let mut app = speaking();
    app.act("a", json!({"kind":"open_app","app":"Notes","from_partial":true,"clause_clear":true}));
    assert!(has(&app.located("a", "Notes", json!("com.apple.Notes")), "perform"));
}

#[test]
fn everything_else_waits() {
    let click = |kind: &str| json!({"kind":kind,"target":{"label":"Downloads","role":"row"}});
    let cases = [
        (click("click"), json!({"role":"button"})),
        (click("click"), json!({"role":"link"})),
        (click("click"), json!({"role":"check box"})),
        (click("click"), json!({"role":"menu item"})),
        (click("click"), json!({"role":"image"})),
        // A label can switch the box beside it.
        (click("click"), json!({"role":"label"})),
        (click("click"), json!({"role":"static text"})),
        (click("click"), json!({"role":"something new"})),
        (click("right_click"), json!({"role":"row"})),
        (click("double_click"), json!({"role":"row"})),
        (json!({"kind":"key","keys":["down"]}), json!({"role":"list"})),
        (json!({"kind":"type","text":"x"}), json!({"role":"text field"})),
        // Such a row is a command.
        (click("click"), json!({"role":"row","app":"Raycast"})),
        (click("click"), json!({"role":"cell","app":"Spotlight"})),
        // It changes the value.
        (json!({"kind":"scroll","dx":0,"dy":50}), json!({"role":"slider"})),
        (json!({"kind":"scroll","dx":0,"dy":50}), json!({"role":"stepper"})),
    ];
    for (step, control) in cases {
        let mut app = speaking();
        app.act("a", common::merged(early(), &step));
        let mut effects = read(&mut app, &control);
        let later = app.now + 3_000;
        effects.extend(pass(&mut app, later, &control));
        assert!(!has(&effects, "perform") && results(&effects).is_empty(), "{step} {control}");
        app.send(json!({"event":"speech","state":"ended"}));
        effects = read(&mut app, &control);
        let later = app.now + 1_000;
        effects.extend(pass(&mut app, later, &control));
        assert!(has(&effects, "perform"), "{step} {control}");
    }
}

#[test]
fn a_step_that_comes_after_the_end_waits_no_longer_than_before() {
    let mut app = speaking();
    app.send(json!({"event":"speech","state":"ended"}));
    let over = app.now;
    tick(&mut app, over + 1_000);
    app.act("a", early());
    let came = app.now;
    read(&mut app, &json!({}));
    assert!(has(&tick(&mut app, came + EDIT_WAIT), "check_target"));
    assert!(has(&read(&mut app, &json!({})), "perform"));
}

#[test]
fn a_step_from_a_whole_sentence_does_not_wait_for_a_noise() {
    let mut app = speaking();
    app.act("a", json!({"from_partial":false}));
    let came = app.now;
    read(&mut app, &json!({}));
    assert!(has(&tick(&mut app, came + EDIT_WAIT), "check_target"));
    assert!(has(&read(&mut app, &json!({})), "perform"));
}

/// The server has the same list, and a test there reads this file too.
#[test]
fn the_list_is_the_one_in_the_contract() {
    let file = Path::new(env!("CARGO_MANIFEST_DIR")).join("../contract/moves_around.json");
    let shared: Value = serde_json::from_str(&std::fs::read_to_string(file).unwrap()).unwrap();
    let shared: Vec<&str> = shared["roles"].as_array().unwrap().iter().map(|role| role.as_str().unwrap()).collect();
    assert_eq!(maximus_core::MOVES_AROUND.to_vec(), shared);
}

/// The sentence stays open for as long as it may, and then somebody else begins to speak again and again.
#[test]
fn an_open_sentence_and_other_voices_together_do_not_hold_a_step_forever() {
    for quiet in [0, 3_000, LIMIT - 100] {
        let mut app = speaking();
        app.act("a", early());
        let came = app.now;
        let mut effects = read(&mut app, &json!({}));
        effects.extend(pass(&mut app, came + quiet, &json!({})));
        assert!(!has(&effects, "perform") && results(&effects).is_empty());
        while app.now < came + 60_000 && !has(&effects, "perform") && results(&effects).is_empty() {
            effects.extend(app.send(json!({"event":"speech","state":"started"})));
            let next = app.now + 1_000;
            effects.extend(pass(&mut app, next, &json!({})));
        }
        // The first of those voices ends the sentence.
        let most = quiet + common::LONGEST_HOLD_MS + 1_000;
        assert!(app.now <= came + most, "{quiet}: {}", app.now - came);
    }
}
