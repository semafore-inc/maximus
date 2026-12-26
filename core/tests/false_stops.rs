//! Steps that were stopped in real use although nothing was wrong, and what has to stay stopped beside them.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has, results};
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

/// Icons grow under the pointer and move when an app opens, so another icon may be there.
#[test]
fn a_dock_icon_runs_under_its_name() {
    for label in ["Claude", "Claude — 2"] {
        assert_eq!(click("Claude", label, in_the_dock("AXDockItem")), "runs", "{label}");
    }
    let badge = json!({"role":"AXDockItem","app":"Dock","bundle":"com.apple.dock","value":"2 notifications"});
    assert_eq!(click("Claude", "Claude — 2 notifications", badge), "runs", "it is what the icon shows now");
    assert_eq!(click("Claude", "Claude Code", in_the_dock("AXDockItem")), "target_changed");
    assert_eq!(click("Claude", "Finder", in_the_dock("AXDockItem")), "target_changed");
    // The level still comes from the icon that is really there.
    assert_eq!(click("Claude", "System Settings", in_the_dock("AXDockItem")), "target_changed");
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

/// A Dock that is hidden shows what is behind it. The result says what that is. If the server calls the icon a button, the
/// core cannot tell that it meant another place, and only a harmless button runs then.
#[test]
fn a_button_behind_a_hidden_dock_is_not_the_icon() {
    assert_eq!(click("Claude", "Send", json!({"role":"button","app":"Mail"})), "target_changed");
    let mut app = App::working();
    app.act("a", json!({"target":{"label":"Claude","role":"dock item"}}));
    let effects = app.seen("a", "Bold", json!({"role":"button","app":"Pages"}));
    assert_eq!(results(&effects)[0].2, "target_changed");
    let sent =
        effects.iter().find(|e| e["payload"]["event"] == "maximus.result" || e.to_string().contains("target_changed"));
    assert!(sent.unwrap().to_string().contains("Bold"), "{sent:?}");
    assert!(find(&effects, "perform").is_none());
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
    let button = json!({"label":"Mom","role":"button"});
    for (kind, ending) in [("click", "done"), ("double_click", "done"), ("right_click", "done")] {
        let effects =
            onto(button.clone(), json!({ "kind": kind }), json!({"label":"Mom","role":"AXRow","app":"WhatsApp"}));
        assert_eq!(told(&effects), (ending.into(), json!({"label":"Mom","role":"row"}), Value::Null), "{kind}");
    }
}

#[test]
fn a_field_is_not_an_area_without_a_name() {
    let field = |role: &str| json!({"label":"Type a message","role":role});
    for said in ["text field", "AXTextArea", "input", "message field", "textbox"] {
        for real in ["group", "row", "cell", "image", "list", "AXUnknown", "button"] {
            for kind in ["click", "double_click"] {
                let effects = onto(field(said), json!({ "kind": kind }), json!({"role":real,"app":"WhatsApp"}));
                let (ending, target, _) = told(&effects);
                assert_eq!((ending.as_str(), &target["label"]), ("target_changed", &json!("")), "{said} {real} {kind}");
            }
        }
        // It may be one all the same.
        for real in ["text area", "web area", "canvas", "scroll area"] {
            assert_eq!(
                told(&onto(field(said), json!({}), json!({"role":real,"app":"WhatsApp"}))).0,
                "done",
                "{said} {real}"
            );
        }
        assert_eq!(
            told(&onto(field(said), json!({}), json!({"label":"Hello","role":"row"}))).0,
            "target_changed",
            "{said}"
        );
    }
    // Icons without a name are common, and a step need not say what it is for.
    for said in [json!({"label":"Search","role":"button"}), json!({"label":"Search"}), json!({})] {
        assert_eq!(told(&onto(said.clone(), json!({}), json!({"role":"button"}))).0, "done", "{said}");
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
