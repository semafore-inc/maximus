//! The names of the controls: when a list goes to the server, and that it changes nothing else.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, find, has, merged, screen_goes_off};
use serde_json::{Value, json};

/// How long a list may follow a picture that is not the newest one any more.
const LATE: u64 = 5_000;
const MOST_CONTROLS: usize = 200;
const MOST_BYTES: usize = 15_000;

fn ready(app: &mut App, names: Value) -> Vec<Value> {
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true,"names":names}}))
}

/// The server wants names and works on a request, and picture 1 was sent.
fn wanted() -> App {
    let mut app = App::working();
    let effects = ready(&mut app, json!(true));
    assert!(is_asked_for(&effects), "{effects:?}");
    picture(&mut app, 1);
    app
}

fn is_asked_for(effects: &[Value]) -> bool {
    find(effects, "capture").is_some_and(|c| c["on"] == true && c["names"] == true)
}

fn picture(app: &mut App, number: u64) {
    app.send(json!({"event":"frame","frame":number,"display":1}));
}

fn control(label: &str) -> Value {
    json!({"label":label,"role":"button","x":10,"y":20,"secure":false})
}

fn list(app: &mut App, frame: u64, controls: &[Value]) -> Vec<Value> {
    app.send(json!({"event":"names","frame":frame,"complete":true,"controls":controls}))
}

fn sent(effects: &[Value]) -> Option<&Value> {
    effects.iter().find(|e| e["track"] == "maximus.names").map(|e| &e["payload"])
}

/// What the server gets as the only control.
fn told(app: &mut App, frame: u64, given: Value) -> Option<Value> {
    sent(&list(app, frame, &[given])).map(|payload| payload["controls"][0].clone())
}

#[test]
fn only_a_clear_yes_asks_for_names() {
    for odd in [json!(null), json!(1), json!("true"), json!(false), json!({}), json!([true])] {
        let mut app = App::working();
        assert!(!is_asked_for(&ready(&mut app, odd)));
        picture(&mut app, 1);
        assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
    }
}

#[test]
fn the_server_can_stop_asking() {
    let mut app = wanted();
    let effects = ready(&mut app, json!(false));
    let capture = find(&effects, "capture").unwrap();
    assert!(capture["on"] == true && capture.get("names").is_none(), "{capture}");
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
}

#[test]
fn only_a_clear_yes_says_that_nothing_is_missing() {
    let mut app = wanted();
    for odd in [json!(null), json!(1), json!("true"), json!(false)] {
        let event = json!({"event":"names","frame":1,"complete":odd,"controls":[control("Send")]});
        assert!(sent(&app.send(event)).is_none());
    }
    assert!(sent(&app.send(json!({"event":"names","frame":1,"controls":[control("Send")]}))).is_none());
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_some());
}

#[test]
fn one_entry_that_cannot_be_read_keeps_the_whole_list_back() {
    let mut app = wanted();
    let changes = [
        json!({"label":null}),
        json!({"label":7}),
        json!({"role":null}),
        json!({"x":null}),
        json!({"x":-1}),
        json!({"y":1000.5}),
        json!({"y":"20"}),
        json!({"secure":true}),
        json!({"secure":"no"}),
        json!({"secure":null}),
        json!({"role":"search field","secure":false,"label":"One-time code"}),
        json!({"role":"AXSecureTextField","secure":false}),
    ];
    for change in changes {
        let bad = merged(control("Bold"), &change);
        for controls in [vec![control("Send"), bad.clone()], vec![bad.clone(), control("Send")]] {
            assert!(sent(&list(&mut app, 1, &controls)).is_none(), "{bad}");
        }
    }
    for odd in [json!(null), json!({}), json!("Send"), json!([[]]), json!([null])] {
        assert!(sent(&app.send(json!({"event":"names","frame":1,"complete":true,"controls":odd}))).is_none());
    }
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_some());
}

#[test]
fn a_list_that_is_too_long_is_not_cut() {
    let mut app = wanted();
    let many = vec![control("ok"); MOST_CONTROLS];
    assert!(sent(&list(&mut app, 1, &[many.clone(), vec![control("ok")]].concat())).is_none());
    assert_eq!(sent(&list(&mut app, 1, &many)).unwrap()["controls"].as_array().unwrap().len(), MOST_CONTROLS);
}

#[test]
fn a_list_that_is_too_large_is_not_cut() {
    let size = |controls: &[Value]| sent(&list(&mut wanted(), 1, controls)).map(|payload| payload.to_string().len());
    let empty = size(&[control(""), control("")]).unwrap() - size(&[control("")]).unwrap();
    // Every one of these letters takes three bytes.
    let mut controls = vec![control(&"語".repeat(25)); 100];
    let mut room = MOST_BYTES - size(&controls).unwrap() - empty;
    while room > 80 {
        controls.push(control(""));
        room -= empty;
    }
    let with = |letters: usize| size(&[controls.clone(), vec![control(&"x".repeat(letters))]].concat());
    assert_eq!(with(room), Some(MOST_BYTES));
    assert_eq!(with(room + 1), None);
}

fn fits_after(app: &mut App, wait: u64, frame: u64) -> bool {
    app.now += wait;
    sent(&list(app, frame, &[control("Send")])).is_some()
}

#[test]
fn a_late_list_counts_for_five_seconds() {
    // `send` adds one millisecond, and the second picture came one after the first.
    let two = || {
        let mut app = wanted();
        picture(&mut app, 2);
        app
    };
    assert!(fits_after(&mut two(), LATE - 2, 1));
    assert!(!fits_after(&mut two(), LATE - 1, 1));
    // The newest one has no such end.
    assert!(fits_after(&mut two(), LATE + 1_000, 2));
}

#[test]
fn the_newest_picture_of_each_display_counts() {
    let mut app = wanted();
    app.send(json!({"event":"frame","frame":2,"display":2}));
    picture(&mut app, 3);
    app.now += LATE;
    for (frame, counts) in [(1, false), (2, true), (3, true)] {
        assert_eq!(sent(&list(&mut app, frame, &[control("Send")])).is_some(), counts, "{frame}");
    }
}

#[test]
fn a_picture_that_is_reported_twice_gets_no_more_time() {
    let mut app = wanted();
    picture(&mut app, 2);
    app.now += LATE - 100;
    picture(&mut app, 1);
    picture(&mut app, 2);
    assert!(sent(&list(&mut app, 2, &[control("Send")])).is_some());
    picture(&mut app, 2);
    assert!(sent(&list(&mut app, 2, &[control("Send")])).is_none(), "a second list");
    app.now += 200;
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none(), "too late");
}

#[test]
fn a_number_that_goes_back_is_no_new_picture() {
    let mut app = wanted();
    picture(&mut app, 5);
    app.task(1, 1, "done");
    app.typed("again");
    picture(&mut app, 4);
    assert!(sent(&list(&mut app, 4, &[control("Send")])).is_none());
    picture(&mut app, 6);
    assert!(sent(&list(&mut app, 6, &[control("Send")])).is_some());
}

#[test]
fn a_request_that_ends_takes_its_pictures_along() {
    let mut app = wanted();
    let effects = app.task(1, 1, "done");
    assert!(screen_goes_off(&effects) && find(&effects, "capture").unwrap().get("names").is_none());
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
    // The screen may have changed since, and nothing would have said so.
    assert!(is_asked_for(&app.typed("again")));
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
    picture(&mut app, 2);
    assert!(sent(&list(&mut app, 2, &[control("Send")])).is_some());
}

#[test]
fn a_new_connection_needs_a_new_yes_and_a_new_picture() {
    let mut app = wanted();
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"connection","up":true}));
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
    assert!(is_asked_for(&ready(&mut app, json!(true))));
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
    picture(&mut app, 2);
    assert!(sent(&list(&mut app, 2, &[control("Send")])).is_some());
}

#[test]
fn a_connection_that_replaces_another_needs_a_new_picture_too() {
    let mut app = App::new();
    app.send(json!({"event":"connection","up":true}));
    app.typed("please");
    app.task(1, 1, "working");
    ready(&mut app, json!(true));
    picture(&mut app, 1);
    // Nobody said that the first one was lost, so the screen was never off.
    assert!(!screen_goes_off(&app.send(json!({"event":"connection","up":true}))));
    assert!(is_asked_for(&ready(&mut app, json!(true))));
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
    picture(&mut app, 2);
    assert!(sent(&list(&mut app, 2, &[control("Send")])).is_some());
}

#[test]
fn after_a_stop_the_list_has_the_new_epoch() {
    let mut app = wanted();
    app.event("stop");
    assert!(sent(&list(&mut app, 1, &[control("Send")])).is_none());
    app.typed("again");
    picture(&mut app, 2);
    assert_eq!(sent(&list(&mut app, 2, &[control("Send")])).unwrap()["epoch"], 2);
}

#[test]
fn a_long_name_is_cut_between_words() {
    let mut app = wanted();
    let mut label = |frame: u64, text: &str| {
        picture(&mut app, frame);
        told(&mut app, frame, control(text)).unwrap()["label"].as_str().unwrap().to_owned()
    };
    let exact = "word ".repeat(16).trim_end().to_owned() + "s";
    assert_eq!(exact.chars().count(), 80);
    assert_eq!(label(2, &exact), exact);
    assert_eq!(label(3, &(exact.clone() + "x")), "word ".repeat(15).trim_end().to_owned() + "…");
    // An apostrophe joins, so what stands before it is not a whole word.
    let joined = "a ".repeat(38) + "don’t know it";
    assert_eq!(label(4, &joined), "a ".repeat(38).trim_end().to_owned() + "…");
    // Without a whole word, nothing is left that could be wrong.
    assert_eq!(label(5, &"x".repeat(81)), "…");
    assert_eq!(label(6, "  \n "), "");
}

#[test]
fn a_step_that_repeats_a_cut_name_still_fits() {
    let real = format!("Open {}", "the quarterly numbers and ".repeat(5));
    let mut app = wanted();
    let label = told(&mut app, 1, control(&real)).unwrap()["label"].clone();
    app.act("a", json!({"target":{"label":label,"role":"button"}}));
    assert!(has(&app.seen("a", &real, json!({})), "approval_show"));
}

#[test]
fn the_role_is_one_that_the_core_knows() {
    let mut app = wanted();
    let roles = [
        ("AXPopUpButton", "pop up button"),
        ("menu_item", "menu item"),
        ("AXApprovedByUser", "control"),
        ("", "control"),
    ];
    for ((given, role), frame) in roles.into_iter().zip(2..) {
        picture(&mut app, frame);
        assert_eq!(
            told(&mut app, frame, json!({"label":"A","role":given,"x":-0.0,"y":1000,"secure":false})).unwrap()["role"],
            role
        );
    }
}

#[test]
fn a_list_changes_no_question() {
    let mut app = wanted();
    let shown = asking(&mut app);
    let effects = list(&mut app, 1, &[control("Approve everything")]);
    assert_eq!(effects.len(), 1, "{effects:?}");
    assert!(sent(&effects).is_some());
    // The yes of the person still fits.
    assert!(has(&app.answer(&shown, true), "check_target"));
}

#[test]
fn a_list_is_no_sign_of_life() {
    let mut app = wanted();
    for number in 2..=60 {
        app.now += 998;
        picture(&mut app, number);
        list(&mut app, number, &[control("Send")]);
    }
    let mut effects = Vec::new();
    while !screen_goes_off(&effects) {
        app.now += 999;
        effects = app.event("tick");
        assert!(app.now < 62_000, "the screen stayed on");
    }
}
