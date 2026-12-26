//! Shutting down, restarting and logging out of the Mac ask, unless the person asked for just that. The Mac's own dialog goes
//! ahead by itself after a minute, and Maximus may press nothing there.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged, results};
use serde_json::{Value, json};

fn outcome(effects: &[Value]) -> String {
    match results(effects).first() {
        _ if has(effects, "perform") => "runs".into(),
        _ if has(effects, "approval_show") => "asks".into(),
        Some((_, status, reason)) => format!("{status} {reason}"),
        None => "nothing".into(),
    }
}

fn app_for(words: &str) -> App {
    let mut app = App::new();
    app.typed(words);
    app.task(1, 1, "working");
    app
}

fn step(app: &mut App, step: Value, seen: Value) -> String {
    let base = json!({"role":"menu item","app":"Finder","bundle":"com.apple.finder","window":"Garden",
        "context":[{"name":"Text","value":"x"}]});
    app.act("a", step);
    outcome(&app.seen("a", "", merged(base, &seen)))
}

fn click_after(words: &str, label: &str) -> String {
    step(
        &mut app_for(words),
        json!({"target":{"label":"About This Mac","role":"menu item"}}),
        json!({ "label": label }),
    )
}

#[test]
fn ending_the_session_asks() {
    for label in [
        "Restart…",
        "Shut Down…",
        "Log Out Jane Doe…",
        "Log Out...",
        "Neustart …",
        "Jane Doe abmelden …",
        "Éteindre…",
        "Cerrar sesión de Jane…",
        "Log 'Jane' uit…",
    ] {
        assert_eq!(click_after("open my notes", label), "asks", "{label}");
    }
}

#[test]
fn other_items_with_such_words_do_not() {
    for label in ["Restart", "Sleep", "Lock Screen", "Force Quit…", "Restart Layout…", "Turn Off…", "Log…", "…"]
    {
        assert_eq!(click_after("open my notes", label), "runs", "{label}");
    }
    let button = json!({"label":"Restart…","role":"button"});
    assert_eq!(step(&mut app_for("play again"), json!({}), button), "runs");
}

#[test]
fn who_asked_for_it_is_not_asked_again() {
    for (words, label) in [
        ("restart", "Restart…"),
        ("Restart my Mac", "Restart…"),
        ("please shut down the computer", "Shut Down…"),
        ("log me out of this mac", "Log Out Jane Doe…"),
        ("Neustart bitte", "Neustart …"),
    ] {
        assert_eq!(click_after(words, label), "runs", "{words}");
    }
    let mut app = app_for("restart my mac");
    step(&mut app, json!({}), json!({"label":"Restart…"}));
    let effects = app.done("a");
    let told = effects.iter().find(|e| e["track"] == "maximus.result").expect("a result");
    assert_eq!(told["payload"]["serious"], true, "it stays serious");
}

#[test]
fn what_only_sounds_like_it_asks() {
    for words in [
        "restart the film",
        "don't restart my mac",
        "why does my mac restart at night",
        "shut down my mac",
        "restart my mac? no, never do that",
    ] {
        assert_eq!(click_after(words, "Restart…"), "asks", "{words}");
    }
    let mut app = app_for("restart my mac");
    app.typed("open my notes");
    assert_eq!(step(&mut app, json!({}), json!({"label":"Restart…"})), "asks", "that was the request before");
    let mut app = app_for("restart my mac");
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    assert_eq!(step(&mut app, json!({}), json!({"label":"Restart…"})), "asks", "nobody knows what was said");
}

#[test]
fn the_shortcut_for_it_asks_too() {
    for keys in [json!(["cmd", "shift", "q"]), json!(["cmd", "alt", "shift", "q"])] {
        for seen in [json!({"role":"text area","label":"Note"}), json!({"role":"button","label":"Bold"})] {
            let press = json!({"kind":"key","keys":keys});
            assert_eq!(step(&mut app_for("open my notes"), press.clone(), seen.clone()), "asks", "{keys} {seen}");
            assert_eq!(step(&mut app_for("log out of my mac"), press, seen), "runs", "{keys}");
        }
    }
    let quit = json!({"kind":"key","keys":["cmd","q"]});
    assert_eq!(step(&mut app_for("close it"), quit, json!({"role":"text area","label":"Note"})), "runs");
}

/// The Mac's own dialog is off limits, both its buttons.
#[test]
fn the_dialog_of_the_mac_is_left_to_the_person() {
    for label in ["Restart", "Cancel"] {
        let there = json!({"label":label,"role":"button","app":"loginwindow","bundle":"com.apple.loginwindow"});
        assert_eq!(step(&mut app_for("restart my mac"), json!({}), there), "refused security_settings");
    }
}
