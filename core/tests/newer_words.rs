//! A message that was asked for waits while something newer is open: it may be a "no, wait". The server has to say what the
//! newer words were. If it does not say so in time, the person is asked.

#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, find, has, merged, results};
use serde_json::{Value, json};

/// How long the server has to answer once the person has finished.
const ANSWER_MS: u64 = 1_500;
/// A step waits no longer than this for it in all.
const LONGEST_MS: u64 = 10_000;

fn speech(app: &mut App, state: &str) -> Vec<Value> {
    app.send(json!({"event":"speech","state":state}))
}

fn tick(app: &mut App, at: u64) -> Vec<Value> {
    app.at(at, json!({"event":"tick"}))
}

fn chat(app: &mut App) -> Vec<Value> {
    let field = json!({"label":"Type a message to Mom","role":"text area","app":"Safari","window":"WhatsApp",
        "value":"Hi","context":[{"name":"Text","value":"Mom"}]});
    app.seen("a", "", field)
}

/// Return is about to send the message that the person asked for.
fn sending() -> App {
    let mut app = App::new();
    app.send(json!({"event":"typed","text":"send mom hi"}));
    app.task(1, 1, "working");
    assert!(has(&press(&mut app), "check_target"));
    app
}

fn press(app: &mut App) -> Vec<Value> {
    let requested = json!({"to":"Mom","text":"Hi"});
    app.act("a", json!({"kind":"key","keys":["return"],"requested":requested}))
}

/// They say something for six seconds. That is longer than a new voice holds a step.
fn corrected(app: &mut App) -> u64 {
    speech(app, "started");
    assert!(!has(&chat(app), "perform"), "the app had looked before they spoke");
    for _ in 0..6 {
        let at = app.now + 1_000;
        if has(&tick(app, at), "check_target") {
            assert!(!has(&chat(app), "perform"));
        }
    }
    let silent = app.now + 1;
    if has(&speech(app, "ended"), "check_target") {
        let effects = chat(app);
        assert!(!has(&effects, "perform"), "it went out in the first silence");
        assert!(!has(&effects, "approval_show"), "the server had no time to answer");
    }
    silent
}

/// Reads the window whenever the core wants to, until this time. Returns every effect.
fn until(app: &mut App, end: u64) -> Vec<Value> {
    let (mut all, mut read) = (Vec::new(), 0);
    while app.now + 100 <= end {
        let at = app.now + 99;
        let mut effects = tick(app, at);
        if app.check != read {
            read = app.check;
            effects.extend(chat(app));
        }
        all.extend(effects);
        app.now = at + 1;
    }
    all
}

#[test]
fn it_does_not_go_out_at_the_first_silence_before_the_correction_is_read() {
    let mut app = sending();
    let silent = corrected(&mut app);
    let effects = until(&mut app, silent + ANSWER_MS - 200);
    assert!(!has(&effects, "perform") && !has(&effects, "approval_show"));
    let newer = app
        .send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":2,"ask":app.ask,"state":"working"}}));
    assert_eq!(results(&newer), [ended("a", "cancelled", "request_changed")]);
}

#[test]
fn without_an_answer_the_person_is_asked() {
    let mut app = sending();
    let silent = corrected(&mut app);
    let effects = until(&mut app, silent + ANSWER_MS + 500);
    assert!(!has(&effects, "perform"));
    assert_eq!(find(&effects, "approval_show").unwrap()["not_as_requested"], "newer_words");
}

#[test]
fn it_goes_out_at_once_if_the_words_were_for_somebody_else() {
    let mut app = sending();
    let older = app.ask;
    corrected(&mut app);
    let settled = app.send(json!({"event":"task","message":
        {"v":1,"epoch":1,"task":"t2","rev":1,"ask":app.ask,"state":"ignored"}}));
    assert!(app.ask > older);
    assert!(has(&settled, "check_target"), "{settled:?}");
    assert!(has(&chat(&mut app), "perform"));
}

#[test]
fn that_the_server_works_is_no_answer() {
    let mut app = sending();
    let silent = corrected(&mut app);
    app.task(1, 1, "working");
    let effects = until(&mut app, silent + ANSWER_MS + 500);
    assert!(!has(&effects, "perform") && has(&effects, "approval_show"));
}

#[test]
fn neither_is_a_step_for_the_new_words() {
    let mut app = sending();
    let silent = corrected(&mut app);
    app.act("b", json!({"label":"Bold"}));
    let effects = until(&mut app, silent + ANSWER_MS + 500);
    assert!(!has(&effects, "perform") && has(&effects, "approval_show"));
}

#[test]
fn typed_words_and_giving_the_computer_back_count_too() {
    for newer in [json!({"event":"typed","text":"no, wait"}), json!({"event":"resume"})] {
        let mut app = sending();
        app.send(newer.clone());
        let mut effects = chat(&mut app);
        let end = app.now + 8_000;
        effects.extend(until(&mut app, end));
        assert!(!has(&effects, "perform"), "{newer}");
        assert!(has(&effects, "approval_show"), "{newer}");
    }
}

#[test]
fn a_step_that_knows_the_newest_words_does_not_wait() {
    let mut app = sending();
    speech(&mut app, "started");
    speech(&mut app, "ended");
    let newest = app.ask;
    app.task(1, 2, "working");
    let step = merged(
        json!({"kind":"key","keys":["return"],"rev":2,"ask":newest}),
        &json!({"id":"c","requested":{"to":"Mom","text":"Hi"}}),
    );
    assert!(has(&app.act("c", step), "check_target"));
}

#[test]
fn sounds_that_come_again_and_again_hold_it_for_a_time_only() {
    let mut app = sending();
    let began = app.now;
    let mut asked = None;
    speech(&mut app, "started");
    chat(&mut app);
    while app.now < began + 3 * LONGEST_MS && asked.is_none() {
        speech(&mut app, "started");
        speech(&mut app, "ended");
        app.task(1, 1, "working");
        let end = app.now + 1_000;
        let effects = until(&mut app, end);
        assert!(!has(&effects, "perform"));
        asked = has(&effects, "approval_show").then_some(app.now);
    }
    let waited = asked.expect("a question") - began;
    assert!((LONGEST_MS - 1_000..LONGEST_MS + 2_500).contains(&waited), "{waited}");
}

#[test]
fn a_message_without_that_permission_asks_as_soon_as_before() {
    let mut app = App::new();
    app.send(json!({"event":"typed","text":"send mom hi"}));
    app.task(1, 1, "working");
    app.act("a", json!({"kind":"key","keys":["return"]}));
    speech(&mut app, "started");
    chat(&mut app);
    let end = app.now + 4_000;
    assert!(!has(&until(&mut app, end), "approval_show"));
    assert!(has(&speech(&mut app, "ended"), "check_target"));
    assert!(has(&chat(&mut app), "approval_show"));
}

/// They said "send mom hi", and the app does not know yet whether the server heard the end of it.
fn unsure() -> App {
    let mut app = App::new();
    speech(&mut app, "started");
    app.send(json!({"event":"speech","state":"ended","unsure":true}));
    app.task(1, 1, "working");
    app
}

fn complete(app: &mut App, cut: &Value) -> Vec<Value> {
    app.send(json!({"event":"speech","state":"complete","cut":cut}))
}

#[test]
fn it_waits_until_the_app_knows_whether_the_sentence_was_heard_to_its_end() {
    for known_before in [false, true] {
        let mut app = unsure();
        if known_before {
            complete(&mut app, &json!(false));
        }
        assert_eq!(has(&press(&mut app), "check_target"), known_before);
        if !known_before {
            assert!(has(&complete(&mut app, &json!(false)), "check_target"));
        }
        assert!(has(&chat(&mut app), "perform"));
    }
}

#[test]
fn it_asks_if_the_end_is_missing_or_nobody_says_so() {
    for news in [Some(json!(true)), Some(json!("yes")), Some(Value::Null), None] {
        let mut app = unsure();
        press(&mut app);
        let mut effects = Vec::new();
        if let Some(cut) = &news {
            effects.extend(complete(&mut app, cut));
            effects.extend(chat(&mut app));
        }
        let end = app.now + ANSWER_MS + 500;
        effects.extend(until(&mut app, end));
        assert!(!has(&effects, "perform"), "{news:?}");
        assert_eq!(find(&effects, "approval_show").unwrap()["not_as_requested"], "unfinished", "{news:?}");
    }
}

#[test]
fn the_news_is_about_the_sentence_that_ended_last() {
    // They speak again by now, and that sentence is whole.
    let mut app = unsure();
    speech(&mut app, "started");
    complete(&mut app, &json!(true));
    speech(&mut app, "ended");
    app.task(1, 1, "working");
    press(&mut app);
    let effects = chat(&mut app);
    assert_eq!(find(&effects, "approval_show").unwrap()["not_as_requested"], "unfinished");
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":1,"ask":app.ask,"state":"done"}}));
    speech(&mut app, "started");
    speech(&mut app, "ended");
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t2","rev":1,"ask":app.ask,"state":"working"}}));
    app.act("b", json!({"kind":"key","keys":["return"],"task":"t2","requested":{"to":"Mom","text":"Hi"}}));
    let field = json!({"label":"Type a message to Mom","role":"text area","app":"Safari","window":"WhatsApp",
        "value":"Hi","context":[{"name":"Text","value":"Mom"}]});
    assert!(has(&app.seen("b", "", field), "perform"), "a new request does not suffer for it");
}

#[test]
fn a_whole_end_does_not_mend_one_that_broke_off_before() {
    let mut app = App::new();
    speech(&mut app, "started");
    app.send(json!({"event":"speech","state":"ended","cut":true}));
    speech(&mut app, "started");
    app.send(json!({"event":"speech","state":"ended","unsure":true}));
    app.task(1, 1, "working");
    complete(&mut app, &json!(false));
    press(&mut app);
    assert_eq!(find(&chat(&mut app), "approval_show").unwrap()["not_as_requested"], "unfinished");
}

#[test]
fn other_steps_do_not_wait_for_the_news() {
    let mut app = unsure();
    assert!(has(&app.act("a", json!({"label":"Bold"})), "check_target"));
}

// ---- Words that nobody answered -------------------------------------------------------------------

fn state(app: &mut App, ask: u64, state: &str) -> Vec<Value> {
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":1,"ask":ask,"state":state}}))
}

/// The server never said what the newer words were, and their request is over by now.
fn asks_because_of_newer_words(app: &mut App, effects: &[Value]) {
    let mut effects = effects.to_vec();
    if has(&effects, "check_target") {
        effects.extend(chat(app));
    }
    let end = app.now + 6_000;
    effects.extend(until(app, end));
    assert!(!has(&effects, "perform"), "it went out although nobody answered the newer words");
    assert_eq!(find(&effects, "approval_show").unwrap()["not_as_requested"], "newer_words");
}

#[test]
fn a_hand_on_the_mouse_does_not_let_unanswered_words_run_out() {
    for spoken in [false, true] {
        for listens in [false, true] {
            let mut app = sending();
            if spoken {
                speech(&mut app, "started");
                speech(&mut app, "ended");
            } else {
                app.send(json!({"event":"typed","text":"no, wait"}));
            }
            if listens {
                state(&mut app, 2, "listening");
            }
            for _ in 0..22 {
                let at = app.now + 500;
                app.at(at, json!({"event":"user_input"}));
            }
            asks_because_of_newer_words(&mut app, &[]);
        }
    }
}

#[test]
fn neither_does_a_step_before_it_that_takes_long() {
    let mut app = App::new();
    app.send(json!({"event":"typed","text":"send mom hi"}));
    app.task(1, 1, "working");
    app.act("first", json!({"label":"Bold"}));
    app.seen("first", "Bold", json!({}));
    press(&mut app);
    app.send(json!({"event":"typed","text":"no, wait"}));
    let late = app.now + 11_000;
    tick(&mut app, late);
    state(&mut app, 1, "working");
    let effects = app.send(json!({"event":"performed","id":"first","ok":true}));
    asks_because_of_newer_words(&mut app, &effects);
}

#[test]
fn neither_does_a_message_that_comes_late() {
    let mut app = App::new();
    app.send(json!({"event":"typed","text":"send mom hi"}));
    app.task(1, 1, "working");
    app.send(json!({"event":"typed","text":"no, wait"}));
    let late = app.now + 11_000;
    tick(&mut app, late);
    let effects = press(&mut app);
    asks_because_of_newer_words(&mut app, &effects);
}

#[test]
fn neither_does_a_short_time_for_every_answer() {
    let mut app = App::new();
    app.send(json!({"event":"settings","settings":{"request_wait_ms":1000}}));
    app.send(json!({"event":"typed","text":"send mom hi"}));
    app.task(1, 1, "working");
    press(&mut app);
    speech(&mut app, "started");
    chat(&mut app);
    let effects = speech(&mut app, "ended");
    asks_because_of_newer_words(&mut app, &effects);
}

#[test]
fn a_message_for_a_later_request_does_not_suffer_for_it() {
    let mut app = App::new();
    app.send(json!({"event":"typed","text":"open the chat"}));
    app.task(1, 1, "working");
    speech(&mut app, "started");
    speech(&mut app, "ended");
    let late = app.now + 11_000;
    tick(&mut app, late);
    app.send(json!({"event":"typed","text":"send mom hi"}));
    state(&mut app, 3, "working");
    press(&mut app);
    assert!(has(&chat(&mut app), "perform"));
}

#[test]
fn what_is_said_after_ignored_in_the_same_breath_is_not_ignored() {
    let mut app = sending();
    speech(&mut app, "started");
    chat(&mut app);
    state(&mut app, 2, "ignored");
    let on = app.now + 1_000;
    tick(&mut app, on);
    let effects = speech(&mut app, "ended"); // "... no, don't send it"
    asks_because_of_newer_words(&mut app, &effects);
}

#[test]
fn words_in_the_sentence_that_the_message_came_from_count_too() {
    // The server should have said that it knew only a part of the sentence.
    for unsure in [false, true] {
        let mut app = App::new();
        speech(&mut app, "started");
        app.task(1, 1, "working");
        press(&mut app);
        let mut effects = app.send(json!({"event":"speech","state":"ended","unsure":unsure}));
        if unsure {
            effects.extend(complete(&mut app, &json!(false)));
        }
        asks_because_of_newer_words(&mut app, &effects);
    }
}

#[test]
fn a_sentence_that_gives_way_to_the_next_has_no_known_end() {
    let mut app = App::new();
    speech(&mut app, "started");
    speech(&mut app, "started");
    speech(&mut app, "ended");
    app.task(1, 1, "working");
    state(&mut app, 2, "ignored");
    press(&mut app);
    assert_eq!(find(&chat(&mut app), "approval_show").unwrap()["not_as_requested"], "unfinished");
}

#[test]
fn an_app_that_cannot_protect_it_asks_at_once() {
    let mut app = App { core: maximus_core::Core::new("{}"), ..App::new() };
    app.send(json!({"event":"typed","text":"send mom hi"}));
    app.task(1, 1, "working");
    press(&mut app);
    speech(&mut app, "started");
    chat(&mut app);
    let voice = app.now + 1_600;
    tick(&mut app, voice);
    let effects = speech(&mut app, "ended");
    assert!(has(&effects, "check_target"));
    assert_eq!(find(&chat(&mut app), "approval_show").unwrap()["not_as_requested"], "abilities");
}
