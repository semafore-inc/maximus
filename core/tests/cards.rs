//! How many cards one request leads to, with a yes to each. `cargo test --test cards -- --nocapture` prints them.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, find, has, results};
use serde_json::{Value, json};

/// A step as `app: label|role: what is done`.
fn cards(steps: &[&str]) -> usize {
    let mut app = App::working();
    let mut cards = 0;
    for (n, step) in steps.iter().enumerate() {
        let id = format!("s{n}");
        let mut parts = step.splitn(3, ": ");
        let (name, control, what) = (parts.next().unwrap(), parts.next().unwrap(), parts.next().unwrap());
        let (label, role) = control.split_once('|').unwrap();
        let action = match what.split_once(' ') {
            Some(("type", text)) => json!({"kind":"type","text":text}),
            Some(("key", keys)) => json!({"kind":"key","keys":keys.split('+').collect::<Vec<_>>()}),
            _ => json!({ "kind": what }),
        };
        let seen =
            json!({"label":label,"role":role,"app":name,"window":"Window","context":[{"name":"Text","value":"x"}]});
        app.act(&id, action);
        let mut effects = app.seen(&id, label, seen.clone());
        if let Some(card) = find(&effects, "approval_show").cloned() {
            cards += 1;
            app.answer(&card, true);
            effects = app.seen(&id, label, seen);
        }
        assert!(has(&effects, "perform"), "{step}: {effects:?}");
        assert_eq!(results(&app.done(&id)), [ended(&id, "done", "")]);
    }
    cards
}

/// What a person would say, the steps, and the cards.
const REQUESTS: &[(&str, &[&str], usize)] = &[
    (
        "send a file in a chat",
        &[
            "WhatsApp: Attach|button: click",
            "WhatsApp: Document|menu item: click",
            "WhatsApp: Budget.pdf|row: click",
            "WhatsApp: Open|button: click",
            "WhatsApp: Send|button: click",
        ],
        1,
    ),
    (
        "send a mail with a file",
        &[
            "Mail: New Message|button: click",
            "Mail: To|text field: type priya@example.com",
            "Mail: Subject|text field: type Chart",
            "Mail: |text area: type Here it is",
            "Mail: Attach|button: click",
            "Mail: Budget.pdf|row: click",
            "Mail: Choose File|button: click",
            "Mail: Send|button: click",
        ],
        1,
    ),
    (
        "order it",
        &[
            "Safari: Add to cart|button: click",
            "Safari: Proceed to checkout|button: click",
            "Safari: City|text field: type Berlin",
            "Safari: Continue|button: click",
            "Safari: Place your order|button: click",
        ],
        1,
    ),
    ("order it with Buy now", &["Safari: Buy now|button: click", "Safari: Place your order|button: click"], 2),
    ("empty the bin", &["Finder: Empty Trash…|menu item: click", "Finder: Empty Trash|button: click"], 2),
    ("delete my account", &["Safari: Delete account|button: click", "Safari: Yes, delete|button: click"], 2),
    ("close without saving", &["TextEdit: |text area: key cmd+w", "TextEdit: Don’t Save|button: click"], 1),
    ("run a command", &["Terminal: shell|text area: type ls", "Terminal: shell|text area: key return"], 2),
    ("run a command, as one step", &["Terminal: shell|text area: type ls\n"], 1),
    (
        "get an app",
        &[
            "App Store: Search|search field: click",
            "App Store: Search|search field: type Numbers",
            "App Store: Search|search field: key return",
            "App Store: Numbers|row: click",
            "App Store: Get|button: click",
            "App Store: Install|button: click",
        ],
        6,
    ),
    (
        "install a program",
        &[
            "Finder: Setup.pkg|row: double_click",
            "Installer: Continue|button: click",
            "Installer: Continue|button: click",
            "Installer: Agree|button: click",
            "Installer: Install|button: click",
            "Installer: Close|button: click",
        ],
        6,
    ),
    (
        "write code",
        &[
            "Code: editor|text area: type a = 1",
            "Code: editor|text area: key return",
            "Code: editor|text area: type b = 2",
            "Code: editor|text area: key cmd+s",
        ],
        4,
    ),
];

#[test]
fn a_request_leads_to_few_cards() {
    for (what, steps, expected) in REQUESTS {
        let got = cards(steps);
        println!("| {what} | {} | {got} |", steps.len());
        assert_eq!(got, *expected, "{what}");
    }
}

fn mail() -> Value {
    json!({"app":"Mail"})
}

/// The app decides that it was a yes, and may say so before or after the words end.
#[test]
fn a_spoken_yes_counts_while_and_after_it_is_said() {
    for is_over in [false, true] {
        let mut app = App::working();
        let card = common::asking(&mut app);
        assert!(!has(&app.send(json!({"event":"speech","state":"started"})), "approval_hide"));
        if is_over {
            assert!(!has(&app.send(json!({"event":"speech","state":"ended"})), "approval_hide"));
        }
        assert!(has(&app.answer(&card, true), "check_target"));
        assert!(has(&app.seen("a", "Send", mail()), "perform"));
    }
}

/// So the app must not report the words of the answer as new speech after it.
#[test]
fn speech_that_starts_after_a_spoken_yes_takes_it_back() {
    let mut app = App::working();
    let card = common::asking(&mut app);
    app.answer(&card, true);
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    assert!(has(&app.seen("a", "Send", mail()), "approval_show"));
}

/// The words of the answer make a request of their own. The one that the card belongs to goes on.
#[test]
fn a_spoken_no_holds_after_its_words_were_ignored() {
    let mut app = App::working();
    let first = app.ask;
    let card = common::asking(&mut app);
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    assert_eq!(results(&app.answer(&card, false)), [ended("a", "denied", "person_said_no")]);
    app.task(1, 1, "ignored");
    app.act("b", json!({"ask":first,"target":{"label":"Send"}}));
    assert_eq!(results(&app.seen("b", "Send", mail())), [ended("b", "denied", "already_denied")]);
}
