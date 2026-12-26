//! The server looked at a step once more after it ran, and says that the person did not ask for it.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has, merged, results};
use serde_json::{Value, json};

const SENTENCE: &str = "You did not ask for this: Click “Got it” in Photos";

fn unasked(app: &mut App, id: &str, extra: Value) -> Vec<Value> {
    let base = json!({"v":1,"epoch":1,"id":id,"effect":"access"});
    app.send(json!({"event":"unasked","message":merged(base, &extra)}))
}

/// The step `a` ran and is done.
fn after(action: Value) -> App {
    let mut app = App::working();
    app.act("a", action);
    assert!(has(&app.seen("a", "Got it", json!({"app":"Photos"})), "perform"));
    app.done("a");
    app
}

fn bar(effects: &[Value]) -> (String, bool) {
    let bar = find(effects, "bar").cloned().unwrap_or_default();
    (bar["text"].as_str().unwrap_or_default().to_owned(), bar["undo"] == true)
}

#[test]
fn it_is_said_in_one_sentence_and_can_be_undone() {
    let effects = unasked(&mut after(json!({})), "a", json!({}));
    assert_eq!(bar(&effects), (SENTENCE.to_owned(), true));
    assert_eq!(find(&effects, "bar").unwrap()["state"], "idle");
}

#[test]
fn undo_is_offered_only_where_it_can_work() {
    for (effect, can) in [
        (json!("none"), true),
        (json!("access"), true),
        (json!("send"), false),
        (json!("delete"), false),
        (json!("pay"), false),
        (json!("run"), false),
        (json!("unclear"), false),
        (json!("something"), false),
        (Value::Null, false),
    ] {
        let effects = unasked(&mut after(json!({})), "a", json!({ "effect": effect }));
        assert_eq!(bar(&effects), (SENTENCE.to_owned(), can), "{effect}");
    }
}

#[test]
fn whatever_follows_stops() {
    let mut app = after(json!({}));
    app.act("b", json!({}));
    app.act("c", json!({}));
    assert!(has(&app.seen("b", "Next", json!({})), "perform"));
    let effects = unasked(&mut app, "a", json!({}));
    assert!(has(&effects, "release_all"), "{effects:?}");
    assert_eq!(results(&effects), [common::ended("c", "cancelled", "not_asked_for")]);
    // The request is over, so the server cannot go on with it.
    app.act("d", json!({}));
    let late = app.act("e", json!({}));
    assert_eq!(results(&late)[0].1, "stale");
}

#[test]
fn a_question_for_a_later_step_goes_away() {
    let mut app = after(json!({}));
    app.act("b", json!({}));
    assert!(has(&app.seen("b", "Send", json!({})), "approval_show"));
    let effects = unasked(&mut app, "a", json!({}));
    assert!(has(&effects, "approval_hide"), "{effects:?}");
    assert_eq!(bar(&effects).0, SENTENCE);
}

#[test]
fn it_counts_once_and_only_for_a_step_that_ran() {
    let mut app = after(json!({}));
    for (id, extra) in [("b", json!({})), ("a", json!({"epoch":2})), ("a", json!({"v":2})), ("a", json!({"id":null}))] {
        assert!(!has(&unasked(&mut app, id, extra.clone()), "bar"), "{id} {extra}");
    }
    assert_eq!(bar(&unasked(&mut app, "a", json!({}))).0, SENTENCE);
    app.typed("undo that");
    app.task(1, 2, "working");
    app.act("b", json!({"rev":2}));
    assert!(results(&unasked(&mut app, "a", json!({}))).is_empty());
    assert!(has(&app.seen("b", "Next", json!({})), "perform"));
}

/// The person looked at it and said yes, whatever the server thinks.
#[test]
fn what_the_person_agreed_to_stands() {
    let mut app = App::working();
    let shown = common::asking(&mut app);
    app.answer(&shown, true);
    let effects = app.seen("a", "Send", json!({"app":"Mail"}));
    assert!(has(&effects, "perform"), "{effects:?}");
    app.done("a");
    assert!(unasked(&mut app, "a", json!({})).is_empty());
}

#[test]
fn a_newer_request_stays_open() {
    let mut app = after(json!({}));
    app.typed("and open the notes");
    let effects = unasked(&mut app, "a", json!({}));
    assert_eq!(bar(&effects).0, SENTENCE);
    app.task(1, 2, "working");
    app.act("b", json!({"rev":2}));
    assert!(has(&app.seen("b", "Notes", json!({})), "perform"));
}

#[test]
fn the_sentence_stays_until_something_newer_is_asked_for() {
    let mut app = after(json!({}));
    unasked(&mut app, "a", json!({}));
    let say =
        |app: &mut App, text: &str| app.send(json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":text}}));
    // What the server says about its work does not hide it.
    assert_eq!(bar(&say(&mut app, "All done")).0, SENTENCE);
    // Neither does a noise.
    common::noise(&mut app);
    assert_eq!(bar(&say(&mut app, "All done")).0, SENTENCE);
    assert_ne!(bar(&app.typed("undo that")).0, SENTENCE);
    let mut app = after(json!({}));
    unasked(&mut app, "a", json!({}));
    assert_ne!(bar(&app.event("stop")).0, SENTENCE);
}

/// The step was judged to delete something, whatever the news says about it.
#[test]
fn the_judgement_of_the_step_counts_as_well() {
    let mut app = App::working();
    let permit = json!({"v":1,"epoch":1,"ask":app.ask,"from":app.ask,"id":"p","effect":"delete","what":"please"});
    app.send(json!({"event":"permit","message":permit}));
    let file = json!({"label":"please.txt","role":"row","app":"Finder","window":"Garden","fields":[],"files":[],"selected":["please.txt"]});
    let on =
        json!({"label":"please.txt","role":"row","window":"Garden","fields":[],"files":[],"selected":["please.txt"]});
    let intent = json!({"effect":"delete","asked":true,"on":on});
    app.act("a", json!({"kind":"key","keys":["cmd","delete"],"permit":"p","intent":intent}));
    let effects = app.seen("a", "please.txt", file);
    assert!(has(&effects, "perform"), "{effects:?}");
    app.done("a");
    assert!(!bar(&unasked(&mut app, "a", json!({"effect":"none"}))).1);
}
