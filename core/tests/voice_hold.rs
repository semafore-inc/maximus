//! Somebody who speaks up while a step waits may want something else. The step waits for a moment, until the server has
//! had time to take up the first words.

#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, LONGEST_HOLD_MS as LONGEST, VOICE_HOLD_MS as HOLD, asking, ended, find, has, results, task_for};
use serde_json::{Value, json};

fn speech(app: &mut App, state: &str) -> Vec<Value> {
    app.send(json!({"event":"speech","state":state}))
}

fn tick(app: &mut App, at: u64) -> Vec<Value> {
    app.at(at, json!({"event":"tick"}))
}

/// A click whose control is being read when the person speaks up. Returns when that was.
fn spoken_into(app: &mut App) -> u64 {
    assert!(has(&app.act("a", json!({})), "check_target"));
    let effects = speech(app, "started");
    assert_eq!(find(&effects, "wake").unwrap()["at_ms"], app.now + HOLD);
    app.now
}

#[test]
fn a_step_waits_when_the_person_speaks_up() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    let effects = app.seen("a", "Bold", json!({}));
    assert!(!has(&effects, "perform") && results(&effects).is_empty());
    assert!(!has(&tick(&mut app, began + HOLD - 1), "check_target"));
    // The screen may have changed meanwhile, so the control is read again.
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn a_step_that_comes_after_the_voice_began_waits_for_the_rest_of_that_time() {
    let mut app = App::working();
    let older = app.ask;
    speech(&mut app, "started");
    let began = app.now;
    assert!(!has(&app.act("a", json!({"ask":older})), "check_target"));
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
}

#[test]
fn a_short_word_holds_it_too_because_the_server_hears_it_later() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    speech(&mut app, "ended");
    assert!(!has(&app.seen("a", "Bold", json!({})), "perform"));
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
}

#[test]
fn a_correction_in_that_time_takes_the_step_back() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    assert_eq!(results(&app.task(1, 2, "working")), [ended("a", "cancelled", "request_changed")]);
    let later = tick(&mut app, began + HOLD);
    assert!(!has(&later, "check_target") && !has(&later, "perform"));
}

#[test]
fn it_goes_on_at_once_if_the_words_were_for_somebody_else() {
    let mut app = App::working();
    spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    speech(&mut app, "ended");
    let ask = json!(app.ask);
    assert!(has(&task_for(&mut app, "t", 1, ask, "ignored"), "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn a_step_for_the_words_themselves_waits_no_longer_than_before() {
    let mut app = App::working();
    speech(&mut app, "started");
    app.task(1, 1, "working");
    assert!(has(&app.act("a", json!({})), "check_target"));
    let came = app.now;
    app.seen("a", "Bold", json!({}));
    assert!(has(&tick(&mut app, came + 400), "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn a_noise_after_that_time_holds_a_step_only_once_more() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    speech(&mut app, "ended");
    assert!(has(&tick(&mut app, began + HOLD), "check_target"));
    speech(&mut app, "started");
    let again = app.now;
    assert!(!has(&app.seen("a", "Bold", json!({})), "perform"));
    assert!(has(&tick(&mut app, again + HOLD), "check_target"));
}

/// A television, or other people in the room. Returns when the step ran. Meanwhile the app reads every control at once,
/// and the server says that it is still at work.
fn runs_with_a_sound_every(app: &mut App, gap: u64, goes_on: bool) -> Option<u64> {
    let began = app.now;
    for at in (began..began + 60_000).step_by(50) {
        let since = (at - began) % gap;
        let mut effects = match since {
            0 => app.at(at, json!({"event":"speech","state":"started"})),
            50 if !goes_on => app.at(at, json!({"event":"speech","state":"ended"})),
            _ => tick(app, at),
        };
        if (at - began) % 5_000 == 4_000 {
            effects.extend(app.task(1, 1, "working"));
        }
        if at == began || has(&effects, "check_target") {
            effects.extend(app.seen("a", "Bold", json!({})));
        }
        if has(&effects, "perform") {
            return Some(at - began);
        }
        assert!(results(&effects).is_empty());
    }
    None
}

#[test]
fn sounds_that_come_again_and_again_hold_a_step_for_four_seconds_in_all() {
    for gap in [200, 1_000, 1_400] {
        for goes_on in [true, false] {
            let mut app = App::working();
            app.act("a", json!({}));
            assert_eq!(runs_with_a_sound_every(&mut app, gap, goes_on), Some(LONGEST), "every {gap} ms");
        }
    }
    let mut app = App::working();
    app.act("a", json!({}));
    assert_eq!(runs_with_a_sound_every(&mut app, HOLD + 100, false), Some(HOLD), "with a break that is long enough");
}

/// A correction that begins late in the noise is still heard in time.
#[test]
fn a_correction_in_the_noise_takes_the_step_back() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    for at in [1_200, 2_400] {
        app.at(began + at, json!({"event":"speech","state":"started"}));
        app.seen("a", "Bold", json!({}));
    }
    assert!(!has(&tick(&mut app, began + 2_400 + HOLD - 1), "check_target"));
    assert_eq!(results(&app.task(1, 2, "working")), [ended("a", "cancelled", "request_changed")]);
}

/// The time while something else keeps the step waiting does not count. Nobody could have run it then.
#[test]
fn the_time_begins_when_only_the_voice_holds_it() {
    let mut app = App::working();
    app.act("a", json!({}));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
    app.act("b", json!({}));
    let began = app.now;
    for at in (0..6_000).step_by(1_000) {
        app.at(began + at, json!({"event":"speech","state":"started"}));
    }
    let over = app.now;
    assert!(!has(&app.send(json!({"event":"performed","id":"a","ok":true})), "check_target"));
    assert!(has(&tick(&mut app, over + HOLD), "check_target"));
}

/// They may move the mouse for longer than the four seconds, and then say what they want instead.
#[test]
fn what_they_say_after_using_the_mouse_holds_it_again() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    for at in (1_000..=5_000).step_by(1_000) {
        app.at(began + at, json!({"event":"user_input","source":"mouse"}));
    }
    app.at(began + 6_400, json!({"event":"speech","state":"started"}));
    // The hand is still now.
    assert!(!has(&tick(&mut app, began + 6_500), "check_target"));
    assert!(!has(&tick(&mut app, began + 6_400 + HOLD - 1), "check_target"));
    assert!(has(&tick(&mut app, began + 6_400 + HOLD), "check_target"));
}

/// The app may have looked before the person spoke, and much can change in the time that it takes to answer.
#[test]
fn a_look_from_before_the_voice_does_not_count_after_the_hold() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    tick(&mut app, began + HOLD);
    let effects = app.seen("a", "Bold", json!({}));
    assert!(!has(&effects, "perform") && has(&effects, "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn drawing_does_not_wait() {
    let mut app = App::working();
    let older = app.ask;
    speech(&mut app, "started");
    assert!(has(&app.act("d", json!({"kind":"circle","text":"here","ask":older})), "draw"));
}

#[test]
fn a_sign_of_life_does_not_end_it() {
    let mut app = App::working();
    spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    // The server also says so before it knows what the words mean.
    assert!(!has(&app.task(1, 1, "working"), "check_target"));
}

#[test]
fn it_goes_on_at_once_when_a_step_for_the_new_words_comes() {
    let mut app = App::working();
    spoken_into(&mut app);
    app.seen("a", "Bold", json!({}));
    let effects = app.act("b", json!({}));
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "a");
}

/// Their words may be the yes.
#[test]
fn a_step_that_they_were_asked_about_does_not_wait() {
    let mut app = App::working();
    let shown = asking(&mut app);
    speech(&mut app, "started");
    assert!(has(&app.answer(&shown, true), "check_target"));
}

#[test]
fn a_question_does_not_come_up_while_the_person_speaks() {
    let mut app = App::working();
    let began = spoken_into(&mut app);
    assert!(!has(&app.seen("a", "Send", json!({})), "approval_show"));
    assert!(!has(&tick(&mut app, began + HOLD), "approval_show"));
}
