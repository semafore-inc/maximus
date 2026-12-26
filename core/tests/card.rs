//! A yes is for what the card is about. A window that goes on around it makes no difference, and all that goes out does.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has, merged, results};
use serde_json::{Value, json};

fn rows(rows: &[(&str, &str)]) -> Value {
    rows.iter().map(|(name, value)| json!({"name": name, "value": value})).collect()
}

fn button(label: &str, app: &str, window: &str, context: &Value) -> Value {
    json!({"label": label, "role": "button", "app": app, "window": window, "context": context})
}

fn chat(history: &str) -> Value {
    let context = rows(&[("Message", "Hi"), ("File named here", "old.pdf"), ("Text", history)]);
    merged(button("Send", "WhatsApp", "Mom", &context), &json!({"around": rows(&[("Message", "Hi")])}))
}

fn mail(changed: &[(&str, &str)], text: &str) -> Value {
    let all = [("To", "ana@example.com"), ("Subject", "Plan"), ("Message", "Hi"), ("Text", "a field without a name")];
    let mut all: Vec<_> =
        all.iter().map(|row| *changed.iter().find(|(name, _)| *name == row.0).unwrap_or(row)).collect();
    all.extend(changed.iter().filter(|(name, _)| !["To", "Subject", "Message", "Text"].contains(name)));
    all.extend([("Text", text), ("Also check", "The window itself")]);
    button("Send", "Mail", "New Message", &rows(&all))
}

fn shop(total: &str, title: &str, text: &str) -> Value {
    button("Place your order", "Safari", title, &rows(&[("Quantity", "1"), ("Text", &format!("{text}\n{total}"))]))
}

fn asks(app: &mut App, id: &str, seen: &Value) -> Value {
    app.act(id, json!({}));
    let effects = app.seen(id, "", seen.clone());
    find(&effects, "approval_show").unwrap_or_else(|| panic!("no question: {effects:?}")).clone()
}

/// What happens if this is there while the question shows, and if it is there after the yes.
fn after(before: &Value, now: &Value) -> (&'static str, &'static str) {
    let mut app = App::working();
    asks(&mut app, "a", before);
    let while_shown = if has(&app.seen("a", "", now.clone()), "approval_hide") { "asks again" } else { "stays" };
    let mut app = App::working();
    let card = asks(&mut app, "a", before);
    app.answer(&card, true);
    let effects = app.seen("a", "", now.clone());
    let after_yes = if has(&effects, "perform") { "runs" } else { "asks again" };
    (while_shown, after_yes)
}

#[test]
fn what_goes_on_around_it_changes_nothing() {
    for (before, now) in [
        (chat("10:00\nHello"), chat("10:01\nHello\nAre you there?")),
        (mail(&[], "10:00"), mail(&[], "10:01")),
        (shop("Total: $12.99", "Shop", "Ad: chairs"), shop("Total: $12.99", "Shop", "Ad: tables")),
        (chat("x"), merged(chat("x"), &json!({"window": "(2) Mom"}))),
        (merged(chat("x"), &json!({"window": "(2) Mom"})), merged(chat("x"), &json!({"window": "(13) Mom"}))),
    ] {
        assert_eq!(after(&before, &now), ("stays", "runs"), "{now}");
    }
}

#[test]
fn whatever_goes_out_counts() {
    let long = |end: &str| format!("{}{end}", "a".repeat(300));
    let near = |rows_near: &[(&str, &str)]| merged(chat("x"), &json!({ "around": rows(rows_near) }));
    for (before, now) in [
        // Whom it is for.
        (chat("x"), merged(chat("x"), &json!({"window": "Dad"}))),
        (mail(&[], "x"), mail(&[("To", "eve@example.com")], "x")),
        (mail(&[("To", &long("a"))], "x"), mail(&[("To", &long("b"))], "x")),
        // One that no list knows.
        (mail(&[("Piilokopio", "ana@example.com")], "x"), mail(&[("Piilokopio", "eve@example.com")], "x")),
        // What is written.
        (near(&[("Message", "Hi")]), near(&[("Message", "Bye")])),
        (near(&[("Message", &long("a"))]), near(&[("Message", &long("b"))])),
        (mail(&[("Subject", &long("a"))], "x"), mail(&[("Subject", &long("b"))], "x")),
        (mail(&[], "x"), mail(&[("Text", "something else")], "x")),
        // What goes with it.
        (chat("x"), near(&[("Message", "Hi"), ("File named here", "taxes.pdf")])),
        (chat("x"), near(&[("Message", "Hi"), ("Caption", "Mine")])),
        // What it costs, and who gets it.
        (shop("Total: $12.99", "Shop", "x"), shop("Total: $92.99", "Shop", "x")),
        (shop(&format!("Total {}: $1", long("")), "Shop", "x"), shop(&format!("Total {}: $9", long("")), "Shop", "x")),
        (shop("Total: $12.99", "Shop", "x"), shop("Total: $12.99", "Other shop", "x")),
    ] {
        assert_eq!(after(&before, &now), ("asks again", "asks again"), "{now}");
    }
}

/// Where the card cannot say what a step does, anything in the window may be about it.
#[test]
fn what_is_not_certain_is_for_the_whole_window() {
    let delete = |text: &str| button("Delete", "Safari", "Settings", &rows(&[("Text", text)]));
    let unknown = |text: &str| button("Send", "WhatsApp", "WhatsApp", &rows(&[("Message", "Hi"), ("Text", text)]));
    for (before, now) in [
        (delete("Delete one photo?"), delete("Delete all photos?")),
        (unknown("Mom"), unknown("Dad")),
        (shop("$12.99", "Shop", "x"), shop("$92.99", "Shop", "x")),
    ] {
        assert_eq!(after(&before, &now), ("asks again", "asks again"), "{now}");
    }
}

/// If the app had to cut something, only running words may be missing.
#[test]
fn a_cut_field_is_not_certain() {
    let cut = |code: &str, rest: &[(&str, &str)]| {
        let mut all = vec![("Not shown", code), ("To", "ana@example.com"), ("Message", "Hi")];
        all.extend(rest);
        button("Send", "Mail", "New Message", &rows(&all))
    };
    let text = [("Text", "The first words")];
    assert_eq!(after(&cut("1", &text), &cut("2", &text)), ("stays", "runs"));
    assert_eq!(after(&cut("1", &[]), &cut("2", &[])), ("asks again", "asks again"));
}

#[test]
fn a_no_holds_while_the_chat_goes_on() {
    let mut app = App::working();
    let card = asks(&mut app, "a", &chat("Hello"));
    app.answer(&card, false);
    app.act("b", json!({}));
    let effects = app.seen("b", "", chat("Hello\nAre you there?"));
    assert_eq!(results(&effects), [common::ended("b", "denied", "already_denied")]);
}

#[test]
fn a_long_window_can_be_answered() {
    let words = |last: &str| format!("{}{last}", "word ".repeat(50_000));
    let card = asks(&mut App::working(), "a", &mail(&[], &words("a")));
    assert_eq!(card["card"]["lines"][0]["name"], "Not read", "{}", card["card"]);
    let details = card["details"].as_array().unwrap();
    let size: usize = details.iter().map(|row| row["value"].as_str().unwrap().chars().count()).sum();
    assert!(size <= 201_000, "{size}");
    for (name, value) in [("To", "ana@example.com"), ("Message", "Hi")] {
        assert!(details.contains(&json!({"name": name, "value": value})), "{name}");
    }
    assert!(details.iter().any(|row| row["name"] == "Not read"), "it says that something is missing");
    assert_eq!(after(&mail(&[], &words("a")), &mail(&[], &words("b"))), ("stays", "runs"));
    // Nobody could review a message like that.
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.seen("a", "", mail(&[("Message", &words("a"))], "x"));
    assert_eq!(results(&effects), [common::ended("a", "refused", "too_much_to_review")]);
}
