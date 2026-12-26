//! A step ends if it would land in an app that came forward after its picture.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, has, merged, results};
use serde_json::{Value, json};

const SAFARI: &str = "com.apple.Safari";
const NOTES: &str = "com.apple.Notes";

fn pictured(app: Value) -> App {
    let mut core = App::working();
    core.send(json!({"event":"frame","frame":10,"display":1,"app":app}));
    core
}

fn runs(app: &mut App, action: Value, seen: Value) -> bool {
    app.act("a", merged(json!({"frame":10}), &action));
    let effects = app.seen("a", "Bold", seen);
    if !has(&effects, "perform") {
        assert_eq!(results(&effects), [ended("a", "stale", "other_app")]);
    }
    has(&effects, "perform")
}

#[test]
fn a_step_does_not_land_in_an_app_that_came_forward() {
    let select_all = || json!({"kind":"key","keys":["cmd","a"]});
    let notes = json!({"front":NOTES,"bundle":NOTES});
    assert!(!runs(&mut pictured(json!(SAFARI)), json!({}), notes.clone()));
    assert!(!runs(&mut pictured(json!(SAFARI)), select_all(), notes.clone()));
    assert!(!runs(
        &mut pictured(json!(SAFARI)),
        json!({"kind":"type","text":"Hi"}),
        merged(notes.clone(), &json!({"role":"text field"}))
    ));
    // It comes before a question.
    assert!(!runs(&mut pictured(json!(SAFARI)), json!({}), merged(notes.clone(), &json!({"label":"Send"}))));

    assert!(runs(&mut pictured(json!(NOTES)), json!({}), notes.clone()));
    assert!(runs(&mut pictured(json!("com.apple.notes")), json!({}), notes));
    // The Dock, the menu bar, or a window behind.
    assert!(runs(&mut pictured(json!(SAFARI)), json!({}), json!({"front":NOTES,"bundle":"com.apple.dock"})));
}

#[test]
fn nothing_changes_if_one_of_them_is_not_known() {
    let notes = json!({"front":NOTES,"bundle":NOTES});
    for app in [Value::Null, json!(""), json!(7)] {
        assert!(runs(&mut pictured(app), json!({}), notes.clone()));
    }
    for front in [Value::Null, json!(""), json!(7)] {
        assert!(runs(&mut pictured(json!(SAFARI)), json!({}), json!({"front":front,"bundle":NOTES})));
    }
    assert!(runs(&mut pictured(json!(SAFARI)), json!({}), json!({"front":NOTES})));
    // Another picture, or the same number on another display.
    assert!(runs(&mut pictured(json!(SAFARI)), json!({"frame":9}), notes.clone()));
    let mut app = pictured(json!(SAFARI));
    app.send(json!({"event":"frame","frame":10,"display":2}));
    assert!(runs(&mut app, json!({"display":2}), notes));
}

/// "Open Notes and make a new note" can be planned from one picture.
#[test]
fn an_app_that_a_step_opened_may_come_forward() {
    let new_note = |frame: u64| json!({"kind":"key","keys":["cmd","n"],"frame":frame});
    let front = |app: &str| json!({"front":app,"bundle":app});
    let opened = || {
        let mut app = pictured(json!(SAFARI));
        app.act("open", json!({"kind":"open_app","app":"Notes","frame":10}));
        assert!(has(&app.located("open", "Notes", json!(NOTES)), "perform"));
        app.done("open");
        app
    };
    assert!(runs(&mut opened(), new_note(10), front(NOTES)));
    assert!(!runs(&mut opened(), new_note(10), front("com.apple.mail")));
    // The next picture showed Safari in front again, so the server did not count on Notes.
    let mut app = opened();
    app.send(json!({"event":"frame","frame":11,"display":1,"app":SAFARI}));
    assert!(!runs(&mut app, new_note(11), front(NOTES)));
}
