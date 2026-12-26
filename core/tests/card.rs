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
    let cut = |code: &str| json!({"context": rows(&[("Not shown", code), ("Message", "Hi")])});
    for (before, now) in [
        (chat("10:00\nHello"), chat("10:01\nHello\nAre you there?")),
        // The app had to cut the history. What is around the field is whole all the same.
        (merged(chat("x"), &cut("1")), merged(chat("y"), &cut("2"))),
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

/// Only in a messenger does the app say what goes out. Anywhere else, anything in the window may be about it.
#[test]
fn elsewhere_the_whole_window_counts() {
    let delete = |more: &[(&str, &str)], text: &str| {
        button("Delete", "Photos", "Photos", &rows(&[more, &[("Text", text)]].concat()))
    };
    let (one, all) = ("Delete one photo?", "Delete all 3,000 photos?");
    let unknown = |text: &str| button("Send", "WhatsApp", "WhatsApp", &rows(&[("Message", "Hi"), ("Text", text)]));
    let not_told = |text: &str| button("Send", "WhatsApp", "Mom", &rows(&[("Message", "Hi"), ("Text", text)]));
    for (before, now) in [
        (delete(&[], one), delete(&[], all)),
        // Something else in the window is selected.
        (delete(&[("Selected", "Library")], one), delete(&[("Selected", "Library")], all)),
        (delete(&[("Around it", "Cancel")], one), delete(&[("Around it", "Cancel")], all)),
        (shop("Total: $500", "Bank", "Pay Alice"), shop("Total: $500", "Bank", "Pay Eve")),
        (shop("$12.99", "Shop", "x"), shop("$92.99", "Shop", "x")),
        // A copy may go to somebody whose name stands in no field.
        (mail(&[], "Copy: Alice"), mail(&[], "Copy: Eve")),
        (unknown("Mom"), unknown("Dad")),
        (not_told("One"), not_told("Two")),
    ] {
        assert_eq!(after(&before, &now), ("asks again", "asks again"), "{now}");
    }
}

/// The last entry with the name `Text` can be a field without a name.
#[test]
fn a_field_without_a_name_counts() {
    let mail =
        |to: &str| button("Send", "Mail", "New Message", &rows(&[("To", "Mom"), ("Message", "Hi"), ("Text", to)]));
    assert_eq!(after(&mail("Ana"), &mail("Eve")), ("asks again", "asks again"));
}

#[test]
fn a_no_is_only_for_what_was_shown() {
    for (before, now) in [
        (shop("Total: $5", "Bank", "Pay Eve"), shop("Total: $5", "Bank", "Pay Alice")),
        (chat("x"), merged(chat("x"), &json!({"around": rows(&[("Message", "Hi"), ("Caption", "Mine")])}))),
    ] {
        let mut app = App::working();
        let card = asks(&mut app, "a", &before);
        app.answer(&card, false);
        asks(&mut app, "b", &now);
    }
}

/// The group around the text of a mail does not hold its files.
#[test]
fn files_beside_the_text_of_a_mail_are_named() {
    let context = rows(&[("To", "Mom"), ("Message", "Hi"), ("File named here", "taxes.pdf"), ("Text", "x")]);
    let seen = merged(button("Send", "Mail", "Plan", &context), &json!({"around": rows(&[("Message", "Hi")])}));
    let card = asks(&mut App::working(), "a", &seen);
    assert!(card["card"]["lines"].to_string().contains("taxes.pdf"), "{}", card["card"]);
}

/// The app says which files go out, also if nothing in the window names them.
#[test]
fn files_that_the_app_reports_are_named() {
    let picture = json!({"files": ["IMG_1.jpg"]});
    for seen in [chat("x"), mail(&[], "x"), button("Share", "Photos", "Library", &rows(&[("Text", "x")]))] {
        let mut app = App::working();
        app.act("a", json!({"effect": "send"}));
        let effects = app.seen("a", "", merged(seen, &picture));
        let card = &find(&effects, "approval_show").unwrap()["card"];
        assert!(
            card["lines"].as_array().unwrap().contains(&json!({"name": "With it", "value": "IMG_1.jpg"})),
            "{card}"
        );
    }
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
    assert_eq!(after(&chat(&words("a")), &chat(&words("b"))), ("stays", "runs"));
    // Nobody could review a message like that.
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.seen("a", "", mail(&[("Message", &words("a"))], "x"));
    assert_eq!(results(&effects), [common::ended("a", "refused", "too_much_to_review")]);
}
