//! A simple request that the device carries out by itself, and when it goes to the server after all.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, find, has, results};
use serde_json::{Value, json};

/// A server that knows what `local` means, and a pointer that rests on the page.
fn ready() -> App {
    let mut app = App::new();
    told(&mut app);
    app
}

fn told(app: &mut App) {
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true,"local":true}}));
    app.send(json!({"event":"pointer","display":1,"x":400,"y":600}));
}

fn scroll(app: &mut App) -> Vec<Value> {
    app.send(json!({"event":"simple","text":"scroll down","action":{"kind":"scroll","dy":500}}))
}

fn back(app: &mut App) -> Vec<Value> {
    app.send(json!({"event":"simple","text":"go back","action":{"kind":"key","keys":["cmd","["]}}))
}

fn page(app: &mut App, id: &str) -> Vec<Value> {
    app.seen(id, "", json!({"role":"web area","app":"Safari","bundle":"com.apple.Safari"}))
}

fn sent<'a>(effects: &'a [Value], track: &str) -> Vec<&'a Value> {
    effects.iter().filter(|e| e["track"] == track).map(|e| &e["payload"]).collect()
}

fn typed(effects: &[Value]) -> Vec<&Value> {
    sent(effects, "maximus.typed")
}

fn local(effects: &[Value]) -> Vec<&Value> {
    sent(effects, "maximus.control").into_iter().filter(|p| p["event"] == "local").collect()
}

#[test]
fn it_runs_without_the_server_and_without_a_picture() {
    let mut app = ready();
    let effects = scroll(&mut app);
    let check = find(&effects, "check_target").expect("the core has the place read first");
    assert_eq!((&check["id"], &check["x"], &check["y"]), (&json!("here-1"), &json!(400.0), &json!(600.0)));
    assert!(typed(&effects).is_empty() && !has(&effects, "capture"), "nothing leaves for it");
    let effects = page(&mut app, "here-1");
    let action = &find(&effects, "perform").expect("it runs")["action"];
    assert_eq!((&action["kind"], &action["dy"]), (&json!("scroll"), &json!(500.0)));
    let effects = app.done("here-1");
    assert!(results(&effects).is_empty(), "the server never proposed it");
    let told = json!({"v":1,"epoch":1,"event":"local","text":"scroll down","status":"done",
        "action":{"kind":"scroll","display":1,"x":400.0,"y":600.0,"dx":0.0,"dy":500.0}});
    assert_eq!(local(&effects), [&told]);
    assert!(typed(&effects).is_empty());
    // The request is over, so the server can start nothing with it.
    app.task(1, 1, "working");
    assert_eq!(results(&app.act("a", json!({"ask":1}))), [ended("a", "stale", "no_request")]);
}

#[test]
fn a_key_runs_the_same_way() {
    let mut app = ready();
    assert!(has(&back(&mut app), "check_target"));
    let effects = page(&mut app, "here-1");
    assert_eq!(find(&effects, "perform").unwrap()["action"]["keys"], json!(["cmd", "["]));
    let effects = app.done("here-1");
    assert_eq!(local(&effects)[0]["action"], json!({"kind":"key","keys":["cmd","["]}));
}

#[test]
fn a_server_that_does_not_know_it_gets_the_words() {
    let mut app = App::new();
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true}}));
    app.send(json!({"event":"pointer","display":1,"x":400,"y":600}));
    let effects = scroll(&mut app);
    assert_eq!(typed(&effects), [&json!({"v":1,"epoch":1,"ask":1,"text":"scroll down"})]);
    assert!(!has(&effects, "check_target"));
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);
}

#[test]
fn a_new_connection_has_to_say_it_again() {
    let mut app = ready();
    app.send(json!({"event":"connection","up":true}));
    app.send(json!({"event":"connection","up":true}));
    assert_eq!(typed(&scroll(&mut app)).len(), 1);
}

#[test]
fn during_work_it_is_a_correction_for_the_server() {
    let mut app = App::working();
    told(&mut app);
    let effects = scroll(&mut app);
    assert_eq!(typed(&effects).len(), 1);
    assert!(!has(&effects, "check_target"));
}

#[test]
fn an_open_request_gets_it_too() {
    let mut app = ready();
    app.typed("open the report"); // the server has not answered yet
    let effects = scroll(&mut app);
    assert_eq!(typed(&effects), [&json!({"v":1,"epoch":1,"ask":2,"text":"scroll down"})]);
    assert!(!has(&effects, "check_target"));
}

#[test]
fn nothing_runs_while_the_person_has_taken_over() {
    let mut app = ready();
    app.send(json!({"event":"user_input","source":"mouse"}));
    let effects = scroll(&mut app);
    assert!(!has(&effects, "check_target") && !has(&effects, "perform"));
    assert_eq!(typed(&effects).len(), 1, "the server gets it, and the core holds its steps as always");
    app.task(1, 1, "working");
    assert!(!has(&app.act("a", json!({"kind":"scroll","dy":500})), "check_target"));
}

#[test]
fn a_hand_on_the_mouse_gives_it_to_the_server() {
    let mut app = ready();
    scroll(&mut app);
    let effects = app.send(json!({"event":"user_input","source":"mouse"}));
    assert_eq!(typed(&effects), [&json!({"v":1,"epoch":1,"ask":1,"text":"scroll down"})]);
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);
    assert!(!has(&page(&mut app, "here-1"), "perform"), "a late reading starts nothing");
    assert!(local(&effects).is_empty() && results(&effects).is_empty());
}

#[test]
fn a_place_that_is_off_limits_is_left_to_the_server() {
    let mut app = ready();
    scroll(&mut app);
    let effects = app.seen("here-1", "Password", json!({"secure":true}));
    assert!(!has(&effects, "perform"));
    assert_eq!(typed(&effects).len(), 1);
    assert!(results(&effects).is_empty());
}

#[test]
fn a_step_that_needs_a_yes_is_left_to_the_server() {
    let mut app = ready();
    back(&mut app);
    // A terminal takes the key as a command.
    let effects = app.seen("here-1", "", json!({"role":"text area","app":"Terminal","bundle":"com.apple.Terminal"}));
    assert!(!has(&effects, "perform") && !has(&effects, "approval_show"));
    assert_eq!(typed(&effects).len(), 1);
}

#[test]
fn only_what_moves_the_view_runs() {
    let mut app = ready();
    scroll(&mut app);
    // Scrolling over a slider changes its value.
    let effects = app.seen("here-1", "Volume", json!({"role":"slider"}));
    assert!(!has(&effects, "perform"));
    assert_eq!(typed(&effects).len(), 1);
}

#[test]
fn a_reading_that_never_comes_gives_it_to_the_server() {
    let mut app = ready();
    scroll(&mut app);
    let effects = app.wait();
    assert_eq!(typed(&effects).len(), 1);
    assert!(!has(&effects, "perform"));
}

#[test]
fn scrolling_needs_to_know_where_the_pointer_is() {
    let mut app = ready();
    app.send(json!({"event":"pointer","display":1}));
    let effects = scroll(&mut app);
    assert!(!has(&effects, "check_target"));
    assert_eq!(typed(&effects).len(), 1);
}

#[test]
fn nothing_else_can_be_done_this_way() {
    for action in [
        json!({"kind":"click","x":5,"y":5,"target":{}}),
        json!({"kind":"type","text":"hello","target":{}}),
        json!({"kind":"open_app","app":"Mail"}),
        json!({"kind":"scroll","dy":5000}),
        json!({"kind":"key","keys":["launch"]}),
        json!("scroll"),
    ] {
        let mut app = ready();
        let effects = app.send(json!({"event":"simple","text":"do it","action":action}));
        assert!(!has(&effects, "check_target"), "{action}");
        assert_eq!(typed(&effects).len(), 1, "{action}");
    }
}

#[test]
fn stop_ends_it_and_sends_nothing() {
    let mut app = ready();
    scroll(&mut app);
    page(&mut app, "here-1");
    let effects = app.event("stop");
    assert!(has(&effects, "release_all"));
    assert!(typed(&effects).is_empty() && local(&effects).is_empty() && results(&effects).is_empty());
    assert!(app.done("here-1").iter().all(|e| e["effect"] != "send"));
}

#[test]
fn a_step_that_may_have_run_is_told_with_the_words() {
    let mut app = ready();
    scroll(&mut app);
    page(&mut app, "here-1");
    let effects = app.send(json!({"event":"performed","id":"here-1","ok":false,"partial":true}));
    assert_eq!(local(&effects)[0]["status"], "unknown");
    assert_eq!(typed(&effects).len(), 1);
    let order: Vec<_> = effects.iter().filter(|e| e["effect"] == "send").map(|e| e["track"].clone()).collect();
    assert_eq!(order[..2], ["maximus.control", "maximus.typed"]);
}

#[test]
fn the_server_cannot_use_its_request() {
    let mut app = ready();
    scroll(&mut app);
    common::task_for(&mut app, "t", 1, json!(1), "working");
    assert_eq!(results(&app.act("a", json!({"ask":1}))), [ended("a", "stale", "no_request")]);
    assert!(has(&page(&mut app, "here-1"), "perform"), "and it cannot end it either");
}

#[test]
fn its_name_cannot_be_used_by_the_server() {
    let mut app = ready();
    scroll(&mut app);
    page(&mut app, "here-1");
    app.done("here-1");
    app.typed("more");
    app.task(1, 1, "working");
    assert!(!has(&app.act("here-1", json!({})), "check_target"));
}

#[test]
fn spoken_words_that_just_ended_can_be_it() {
    let mut app = ready();
    app.send(json!({"event":"speech","state":"started"}));
    let effects =
        app.send(json!({"event":"simple","text":"scroll down","spoken":true,"action":{"kind":"scroll","dy":500}}));
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "here-2");
    assert_eq!(find(&effects, "capture").unwrap()["on"], false, "the spoken request is over");
    app.send(json!({"event":"speech","state":"ended"}));
    assert!(has(&page(&mut app, "here-2"), "perform"));
    assert_eq!(local(&app.done("here-2")).len(), 1);
}

#[test]
fn spoken_words_that_are_not_taken_change_nothing() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    let effects =
        app.send(json!({"event":"simple","text":"scroll down","spoken":true,"action":{"kind":"scroll","dy":500}}));
    assert!(effects.is_empty(), "the app sends the words as always");
    // With other words open, they may belong together.
    let mut app = ready();
    app.typed("open the report");
    app.send(json!({"event":"speech","state":"started"}));
    let effects =
        app.send(json!({"event":"simple","text":"scroll down","spoken":true,"action":{"kind":"scroll","dy":500}}));
    assert!(effects.is_empty());
    // And nobody is speaking here.
    let mut app = ready();
    let effects =
        app.send(json!({"event":"simple","text":"scroll down","spoken":true,"action":{"kind":"scroll","dy":500}}));
    assert!(effects.is_empty());
}

#[test]
fn a_silent_server_is_not_blamed_for_it() {
    let mut app = ready();
    scroll(&mut app);
    page(&mut app, "here-1");
    // The app takes its time. Nothing here waits for the server.
    let effects = app.at(app.now + 29_000, json!({"event":"performed","id":"here-1","ok":true}));
    assert_eq!(local(&effects).len(), 1);
    let bar = effects.iter().rev().find(|e| e["effect"] == "bar").expect("the bar");
    assert_eq!((&bar["state"], &bar["text"]), (&json!("idle"), &json!("")));
}

#[test]
fn the_server_cannot_end_its_request_either() {
    let mut app = App::working();
    app.task(1, 1, "done");
    told(&mut app);
    scroll(&mut app);
    // It guesses the number, and names a task that it had.
    let effects = common::task_for(&mut app, "t", 1, json!(2), "done");
    assert!(typed(&effects).is_empty() && !has(&effects, "release_all"));
    assert!(has(&page(&mut app, "here-2"), "perform"));
    assert_eq!(local(&app.done("here-2")).len(), 1);
}

#[test]
fn the_end_of_a_newer_request_leaves_it_alone() {
    let mut app = ready();
    scroll(&mut app);
    page(&mut app, "here-1");
    app.typed("and open the report");
    app.task(1, 1, "working");
    let effects = app.task(1, 1, "done");
    assert!(!has(&effects, "release_all"), "the step is the person's own, and goes on");
    assert_eq!(local(&app.done("here-1")).len(), 1);
}

#[test]
fn words_that_the_person_has_left_behind_are_not_sent_late() {
    let mut app = ready();
    scroll(&mut app);
    page(&mut app, "here-1");
    assert_eq!(typed(&app.typed("actually open mail")).len(), 1);
    let effects = app.send(json!({"event":"performed","id":"here-1","ok":false}));
    assert!(typed(&effects).is_empty(), "they would look newer than the words that came after them");
    let effects = app.task(1, 1, "working");
    assert!(has(&app.act("a", json!({})), "check_target") || !effects.is_empty());
}

#[test]
fn a_new_connection_is_not_told_its_name() {
    let mut app = ready();
    scroll(&mut app);
    page(&mut app, "here-1");
    app.send(json!({"event":"connection","up":false}));
    let effects = app.send(json!({"event":"connection","up":true}));
    let hello = sent(&effects, "maximus.hello");
    assert_eq!(hello[0]["waiting"], json!([]));
}
