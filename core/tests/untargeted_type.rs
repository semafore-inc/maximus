//! Text without a named field, as right after a shortcut that opens one. Only the control that really has the keyboard counts.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, find, has, results};
use serde_json::{Value, json};

/// The effects of a text without a target, on this control.
fn typed(text: &str, label: &str, seen: Value) -> (App, Vec<Value>) {
    let mut app = App::working();
    act(&mut app, "a", text);
    let effects = app.seen("a", label, seen);
    (app, effects)
}

fn act(app: &mut App, id: &str, text: &str) -> Vec<Value> {
    app.send(json!({"event":"action","message":{"v":1,"epoch":1,"task":"t","rev":1,"ask":app.ask,"id":id,"frame":1,
        "display":1,"kind":"type","text":text}}))
}

#[test]
fn it_goes_to_the_field_that_has_the_keyboard() {
    for role in ["text field", "AXTextArea", "search field", "combo box", "cell"] {
        let (_, effects) = typed("weather", "Anything", json!({ "role": role }));
        let action = &find(&effects, "perform").expect(role)["action"];
        assert_eq!((&action["text"], action.get("target")), (&json!("weather"), None), "{role}");
    }
}

#[test]
fn it_goes_nowhere_else() {
    for role in ["button", "link", "group", "web area", "window", "image", "row", "AXUnknown", ""] {
        let (mut app, effects) = typed("weather", "Anything", json!({ "role": role }));
        assert_eq!(results(&effects), [ended("a", "refused", "takes_no_text")], "{role}");
        // A named target gets a second try, because some apps call a field a button. This has no name to go by.
        act(&mut app, "b", "weather");
        let again = app.seen("b", "Anything", json!({ "role": role }));
        assert_eq!(results(&again), [ended("b", "refused", "takes_no_text")], "{role}");
    }
}

#[test]
fn what_is_never_typed_into_stays_so() {
    for (seen, status, reason) in [
        (json!({"role":"text field","secure":true}), "refused", "secure_field"),
        (json!({"role":"text field","secure":null}), "refused", "secure_field"),
        (json!({"role":"AXSecureTextField"}), "refused", "secure_field"),
        (json!({"role":"text field","own":true}), "refused", "own_controls"),
        (json!({"role":"text field","found":false}), "stale", "target_not_found"),
    ] {
        let (_, effects) = typed("weather", "Anything", seen.clone());
        assert_eq!(results(&effects), [ended("a", status, reason)], "{seen}");
    }
    let (_, effects) = typed("weather", "Password", json!({"role":"text field"}));
    assert_eq!(results(&effects), [ended("a", "refused", "secure_field")]);
}

#[test]
fn it_asks_whenever_a_named_one_would() {
    let terminal = json!({"role":"text area","app":"Terminal","bundle":"com.apple.Terminal"});
    let message = json!({"role":"text area","app":"Messages","bundle":"com.apple.MobileSMS"});
    let document = json!({"role":"text area","app":"TextEdit","bundle":"com.apple.TextEdit"});
    for (text, seen) in [("ls", terminal), ("hello\n", message), ("hello", document)] {
        let mut named = App::working();
        named.act("a", json!({"kind":"type","text":text}));
        let asks = has(&named.seen("a", "", seen.clone()), "approval_show");
        assert_eq!(has(&typed(text, "", seen.clone()).1, "approval_show"), asks, "{text} {seen}");
    }
}

/// The app looks once more for a field that is about to get the keyboard. It knows by the target that text is coming.
#[test]
fn the_look_still_says_that_text_is_coming() {
    let mut app = App::working();
    let effects = act(&mut app, "a", "weather");
    assert!(find(&effects, "check_target").expect("a look")["target"].is_object());
    let keys = app.act("b", json!({"kind":"key","keys":["cmd","t"]}));
    assert!(find(&keys, "check_target").is_none_or(|look| look["target"].is_null()));
}

#[test]
fn a_target_that_is_there_has_to_be_right() {
    for target in [Value::Null, json!("field"), json!([]), json!({"label":7})] {
        let mut app = App::working();
        let effects = app.act("a", json!({"kind":"type","text":"weather","target":target}));
        assert_eq!(results(&effects), [ended("a", "refused", "bad_fields")], "{target}");
    }
}

#[test]
fn a_click_still_needs_its_target() {
    let mut app = App::working();
    let effects = app.act("a", json!({"kind":"click","target":null}));
    assert_eq!(results(&effects), [ended("a", "refused", "bad_fields")]);
}
