//! Everyday steps on made-up controls: which run at once and which ask. `cargo test --test everyday -- --nocapture`
//! prints the table.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged, results};
use serde_json::{Value, json};

fn outcome(action: &Value, seen: &Value) -> String {
    let mut app = App::working();
    app.act("a", merged(json!({"target":{"label":seen["label"].as_str().unwrap_or("")}}), action));
    let effects = app.seen("a", "", merged(seen.clone(), &json!({"names":seen["names"]})));
    match results(&effects).first() {
        _ if has(&effects, "perform") => "runs".into(),
        _ if has(&effects, "approval_show") => "asks".into(),
        other => format!("{other:?}"),
    }
}

/// Where, what a person would say, the control as `label|role`, the step, and what should happen.
const STEPS: &[(&str, &str, &str, &str, &str)] = &[
    ("Finder", "new folder with the menu", "New Folder|menu item", "click", "runs"),
    ("Finder", "new folder with cmd+shift+n", "|outline", "cmd+shift+n", "runs"),
    ("Finder", "go to the desktop with cmd+shift+d", "|outline", "cmd+shift+d", "runs"),
    ("Finder", "open the menu Go", "Go|menu bar item", "click", "runs"),
    ("Finder", "rename with Return", "Budget|row", "return", "runs"),
    ("Finder", "move a file to the Trash with cmd+delete", "Budget.pdf|row", "cmd+delete", "runs"),
    ("Finder", "open a document", "Budget.pdf|row", "double_click", "runs"),
    ("Finder", "open an app", "Calculator|row", "double_click", "runs"),
    ("Finder", "open an installer", "Setup.pkg|row", "double_click", "asks"),
    ("Finder", "empty the Trash", "Empty Trash|button", "click", "asks"),
    ("Finder", "empty the Trash with cmd+shift+delete", "|outline", "cmd+shift+delete", "asks"),
    ("Mail", "write a new mail", "New Message|button", "click", "runs"),
    ("Mail", "answer a mail", "Reply|button", "click", "runs"),
    ("Mail", "forward a mail", "Forward|button", "click", "runs"),
    ("Mail", "read a mail about a payment", "Pay your rent|row", "click", "runs"),
    ("Mail", "write several lines", "|text area", "type:Hi,\nsee you", "runs"),
    ("Mail", "put a mail in the bin", "Move to Trash|button", "click", "runs"),
    ("Mail", "delete a mail", "Delete|button", "click", "asks"),
    ("Mail", "send it", "Send|button", "click", "asks"),
    ("Mail", "send it with cmd+shift+d", "|text area", "cmd+shift+d", "asks"),
    ("WhatsApp Web", "search for a chat", "Search or start a new chat|text field", "type:Mom", "runs"),
    ("WhatsApp Web", "open a chat", "Mom|row", "click", "runs"),
    ("WhatsApp Web", "write a message", "Type a message|text area", "type:Hi", "runs"),
    ("WhatsApp Web", "attach something", "Attach|button", "click", "runs"),
    ("WhatsApp Web", "send with Return", "Type a message|text area", "return", "asks"),
    ("WhatsApp Web", "send with the button", "Send|button", "click", "asks"),
    ("WhatsApp Web", "call someone", "Voice call|button", "click", "asks"),
    ("Safari", "reload with cmd+r", "|web area", "cmd+r", "runs"),
    ("Safari", "reopen a closed tab", "|web area", "cmd+shift+t", "runs"),
    ("Safari", "follow a link", "Email us|link", "click", "runs"),
    ("Safari", "accept cookies", "Accept all cookies|button", "click", "runs"),
    ("Safari", "sign in", "Sign in|button", "click", "runs"),
    ("Safari", "press an icon without a name", "|button", "click", "runs"),
    ("Safari", "press a button in German", "Weiter|button", "click", "runs"),
    ("Safari", "download a file", "Download|button", "click", "runs"),
    ("Safari", "search on a page", "Search|search field", "return", "runs"),
    ("Safari", "fill in a one-line form", "City|text field", "return", "runs"),
    ("Safari", "publish a post", "Post|button", "click", "asks"),
    ("Safari", "accept a contract", "I agree|button", "click", "asks"),
    ("Notes", "new note", "New Note|button", "click", "runs"),
    ("Notes", "write a list", "|text area", "type:Milk\nBread", "runs"),
    ("Notes", "clear the formatting", "Clear formatting|menu item", "click", "runs"),
    ("Notes", "print", "Print|menu item", "click", "runs"),
    ("Notes", "close the app", "|text area", "cmd+q", "runs"),
    ("Notes", "delete a note", "Delete|menu item", "click", "runs"),
    ("Calendar", "new event", "New Event|button", "click", "runs"),
    ("Calendar", "quick event", "Create Quick Event|button", "click", "runs"),
    ("Calendar", "move an event", "Lunch|static text", "click", "runs"),
    ("Calendar", "invite people", "Invite|button", "click", "asks"),
    ("Calculator", "multiply", "Multiply|button", "click", "runs"),
    ("Calculator", "all clear", "All Clear|button", "click", "runs"),
    ("Calculator", "type a sum", "|group", "type:12*7", "runs"),
    ("TextEdit", "write in a new document", "|text area", "type:Milk", "runs"),
    ("TextEdit", "make plain text", "Make Plain Text|menu item", "click", "runs"),
    ("TextEdit", "close without saving", "Don’t Save|button", "click", "asks"),
    ("Shop", "look at a product", "Headphones $59|link", "click", "runs"),
    ("Shop", "put it in the cart", "Add to cart|button", "click", "runs"),
    ("Shop", "go to the checkout", "Proceed to checkout|button", "click", "runs"),
    ("Shop", "order", "Place your order|button", "click", "asks"),
    ("Shop", "pay", "Pay $59.00|button", "click", "asks"),
    ("Bank", "look at an account", "Savings account|link", "click", "runs"),
    ("Bank", "start a transfer", "New transfer|button", "click", "runs"),
    ("Bank", "move money", "Transfer funds|button", "click", "asks"),
    ("Terminal", "type a command", "shell|text area", "type:ls", "asks"),
    ("Terminal", "run it", "shell|text area", "return", "asks"),
    ("App Store", "install an app", "Get|button", "click", "asks"),
];

/// The same for steps that went wrong on a real Mac: what the server meant and what was there, each as `label|role`. A step
/// that is `turned back` does not count as done, and the server looks again.
const REAL_STEPS: &[(&str, &str, &str, &str, &str)] = &[
    ("Claude", "open a chat in the side bar", "New idea|button", "New idea|AXRow", "runs"),
    ("Finder", "choose a file in a list", "Budget.pdf|row", "Budget.pdf|AXCell", "runs"),
    ("Dock", "open an app", "Claude|button", "Claude|AXDockItem", "runs"),
    ("Dock", "open an app whose icon tells something", "Claude|button", "Claude, 2 new|AXDockItem", "turned back"),
    ("Dock", "click beside the icons", "Claude|button", "|AXList", "turned back"),
    ("WhatsApp", "click into the message field, and hit it", "Type a message|text field", "|AXTextArea", "runs"),
    (
        "WhatsApp",
        "click into the message field, but hit an area",
        "Type a message|text field",
        "|AXGroup",
        "turned back",
    ),
    ("WhatsApp", "click into the message field, but hit a row", "Type a message|text field", "|AXCell", "turned back"),
];

fn real_result(app: &str, meant: &str, there: &str) -> String {
    let (label, role) = meant.split_once('|').unwrap();
    let (real, real_role) = there.split_once('|').unwrap();
    // The app often cannot tell whether a row or an icon hides what is typed.
    let secure = if matches!(real_role, "AXRow" | "AXCell" | "AXDockItem") { Value::Null } else { json!(false) };
    let bundle = if app == "Dock" { json!("com.apple.dock") } else { Value::Null };
    let seen = json!({"label":real,"role":real_role,"secure":secure,"app":app,"bundle":bundle,"window":"Window"});
    let action = json!({"kind":"click","target":{"label":label,"role":role}});
    match outcome(&action, &seen) {
        ended if ended.contains("target_changed") => "turned back".into(),
        other => other,
    }
}

#[test]
fn steps_that_went_wrong_on_a_real_mac() {
    let mut wrong = Vec::new();
    for (app, what, meant, there, expected) in REAL_STEPS {
        let got = real_result(app, meant, there);
        println!("| {app} | {what} | {there} | {got} |");
        if got != *expected {
            wrong.push(format!("{app}: {what}: {got}, not {expected}"));
        }
    }
    assert!(wrong.is_empty(), "{wrong:#?}");
}

fn result(place: &str, control: &str, step: &str) -> String {
    let (label, role) = control.split_once('|').unwrap();
    let (app, window) = match place {
        "WhatsApp Web" => ("Safari", "WhatsApp"),
        "Shop" | "Bank" => ("Safari", place),
        app => (app, "Window"),
    };
    let action = match step {
        "click" | "double_click" => json!({ "kind": step }),
        _ if step.starts_with("type:") => json!({"kind":"type","text":&step[5..]}),
        _ => json!({"kind":"key","keys":step.split('+').collect::<Vec<_>>()}),
    };
    outcome(&action, &json!({"label":label,"role":role,"app":app,"window":window}))
}

#[test]
fn everyday_steps_run_and_only_serious_ones_ask() {
    let mut wrong = Vec::new();
    for (place, what, control, step, expected) in STEPS {
        let got = result(place, control, step);
        println!("| {place} | {what} | {} | {got} |", control.split('|').next().unwrap());
        if got != *expected {
            wrong.push(format!("{place}: {what}: {got}"));
        }
    }
    assert!(wrong.is_empty(), "{wrong:#?}");
}
