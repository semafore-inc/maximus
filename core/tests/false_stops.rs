//! Steps that were stopped in real use although nothing was wrong, and what has to stay stopped beside them.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, results};
use serde_json::{Value, json};

/// What becomes of a step on this control: `runs`, `asks`, or how it ended.
fn outcome(action: Value, label: &str, seen: Value) -> String {
    let mut app = App::working();
    app.act("a", action);
    let effects = app.seen("a", label, seen);
    if has(&effects, "perform") {
        return "runs".into();
    }
    if has(&effects, "approval_show") {
        return "asks".into();
    }
    results(&effects).first().map_or_else(|| "nothing".into(), |ended| ended.2.clone())
}

fn click(named: &str, label: &str, seen: Value) -> String {
    outcome(json!({"target":{"label":named,"role":"button"}}), label, seen)
}

#[test]
fn a_row_that_did_not_say_whether_it_is_secret_is_no_password_field() {
    for role in ["AXRow", "outline row", "list item", "tree item", "cell", "AXDockItem"] {
        let seen = json!({"role":role,"secure":null,"app":"Finder"});
        assert_eq!(click("Claude window", "Claude window", seen), "runs", "{role}");
    }
}

#[test]
fn a_row_whose_name_was_not_read_either_asks() {
    assert_eq!(click("Claude window", "", json!({"role":"AXRow","secure":null,"app":"Safari"})), "asks");
}

#[test]
fn what_may_be_a_password_field_stays_refused() {
    for seen in [
        json!({"role":"AXRow","secure":true}),
        json!({"role":"text field","secure":null}),
        json!({"role":"text area","secure":null}),
        json!({"role":"button","secure":null}),
        json!({"role":"group","secure":null}),
        json!({"role":"AXUnknown","secure":null}),
        json!({"role":"","secure":null}),
        json!({"role":"AXSecureTextField","secure":false}),
    ] {
        assert_eq!(click("Claude window", "Claude window", seen.clone()), "secure_field", "{seen}");
    }
    let row = json!({"role":"AXRow","secure":null,"found":false});
    assert_ne!(click("Claude window", "Claude window", row), "runs");
}

fn in_the_dock(role: &str) -> Value {
    json!({"role":role,"app":"Dock","bundle":"com.apple.dock"})
}

/// Icons grow under the pointer and move when an app opens, so another icon may be there. That only opens an app.
#[test]
fn a_dock_icon_runs_under_any_name() {
    for label in ["Claude", "Finder", "Claude — 2 notifications"] {
        assert_eq!(click("Claude", label, in_the_dock("AXDockItem")), "runs", "{label}");
    }
    // The level still comes from the icon that is really there.
    assert_eq!(click("Claude", "System Settings", in_the_dock("AXDockItem")), "asks");
    assert_eq!(click("System Settings", "System Settings", in_the_dock("AXDockItem")), "asks");
}

/// Beside an icon a click does nothing, so it must not count as done.
#[test]
fn the_dock_beside_an_icon_is_not_the_icon() {
    for role in ["AXList", "AXApplication"] {
        assert_eq!(click("Claude", "", in_the_dock(role)), "target_changed", "{role}");
    }
    // The list of another app is no strip of icons.
    assert_eq!(click("Claude", "", json!({"role":"AXList","app":"Notes"})), "runs");
}

/// Stage Manager's row of windows and the app switcher answer only in part. No password is ever typed into them.
#[test]
fn the_windows_and_apps_of_macos_are_no_password_fields() {
    let seen =
        |bundle: &str, role: &str, secure: Value| json!({"role":role,"secure":secure,"app":"macOS","bundle":bundle});
    for role in ["button", "group", "image"] {
        for bundle in ["com.apple.WindowManager", "com.apple.dock"] {
            assert_eq!(
                click("Notes", "", seen(bundle, role, Value::Null)),
                "asks",
                "{bundle} {role}: its name was not read"
            );
        }
        assert_eq!(click("Notes", "Notes", seen("com.example.dock", role, Value::Null)), "secure_field", "{role}");
    }
    assert_eq!(
        click("Claude", "", seen("com.apple.dock", "AXList", Value::Null)),
        "target_changed",
        "beside the icons"
    );
    for bundle in ["com.apple.WindowManager", "com.apple.dock"] {
        // The search field over all apps belongs to the Dock too. A role that was not read could be a field.
        for role in ["text field", "search field", "combo box", "AXUnknown", ""] {
            assert_eq!(click("Notes", "Notes", seen(bundle, role, Value::Null)), "secure_field", "{bundle} {role}");
        }
        assert_eq!(click("Notes", "Notes", seen(bundle, "button", json!(true))), "secure_field");
        assert_eq!(click("Password", "Password", seen(bundle, "button", Value::Null)), "secure_field");
    }
}

fn onto(target: Value, kind: Value, seen: Value) -> Vec<Value> {
    let mut app = App::working();
    app.act("a", common::merged(json!({ "target": target }), &kind));
    let effects = app.seen("a", "", seen);
    if has(&effects, "perform") { app.done("a") } else { effects }
}

fn told(effects: &[Value]) -> (String, Value, Value) {
    let result = &effects.iter().find(|e| e["track"] == "maximus.result").expect("a result")["payload"];
    let ending = result["reason"].as_str().or(result["status"].as_str()).unwrap().to_owned();
    (ending, result["target"].clone(), result["no_field"].clone())
}

#[test]
fn a_click_says_what_it_hit() {
    let button = json!({"label":"Search","role":"button"});
    for (kind, ending) in [("click", "done"), ("double_click", "done"), ("right_click", "done")] {
        let effects =
            onto(button.clone(), json!({ "kind": kind }), json!({"label":"Mom","role":"AXRow","app":"WhatsApp"}));
        assert_eq!(told(&effects), (ending.into(), json!({"label":"Mom","role":"row"}), Value::Null), "{kind}");
    }
}

#[test]
fn text_without_a_field_says_so() {
    let (text, key) = (json!({"kind":"type","text":"12*7"}), json!({"kind":"key","keys":["cmd","a"]}));
    for (kind, role, no_field) in [
        (&text, "group", json!(true)),
        (&key, "outline", json!(true)),
        (&text, "text area", Value::Null),
        (&key, "search field", Value::Null),
        (&text, "cell", Value::Null),
    ] {
        let effects = onto(json!({}), kind.clone(), json!({"role":role,"app":"Calculator"}));
        assert_eq!(told(&effects), ("done".into(), json!({"label":"","role":role}), no_field), "{role}");
    }
    let nowhere = onto(json!({}), text, json!({"role":"","found":false,"secure":false}));
    assert_eq!(told(&nowhere), ("target_not_found".into(), Value::Null, json!(true)));
}

#[test]
fn a_refused_step_names_nothing() {
    for kind in [json!({}), json!({"kind":"type","text":"x"}), json!({"kind":"key","keys":["tab"]})] {
        let effects = onto(json!({}), kind, json!({"label":"My bank","role":"text field","secure":true}));
        assert_eq!(told(&effects), ("secure_field".into(), Value::Null, Value::Null));
    }
}
