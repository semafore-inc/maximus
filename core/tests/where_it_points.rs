//! An ordinary click runs where the model points, whatever the control there is called. What stops it is a fact: the spot
//! no longer looks the way it did in the picture that the step was based on.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, find, has, merged, results};
use serde_json::{Value, json};

const MOVED: &str = "stale screen_moved";

fn outcome(effects: &[Value]) -> String {
    match results(effects).first() {
        _ if has(effects, "perform") => "runs".into(),
        _ if has(effects, "approval_show") => "asks".into(),
        Some((_, status, reason)) => format!("{status} {reason}"),
        None => "nothing".into(),
    }
}

fn act(app: &mut App, id: &str, step: Value, seen: Value) -> String {
    let base = json!({"secure":false,"app":"Garden","window":"Chat","context":[{"name":"Text","value":"x"}]});
    app.act(id, step);
    outcome(&app.seen(id, "", merged(base, &seen)))
}

fn once(step: Value, seen: Value) -> String {
    act(&mut App::working(), "a", step, seen)
}

fn meant(label: &str, role: &str) -> Value {
    json!({"target":{"label":label,"role":role}})
}

#[test]
fn an_ordinary_step_runs_whatever_the_control_is_called() {
    for (label, role) in [("Lupe", "button"), ("", "group"), ("Chat", "group"), ("", "image"), ("Bold", "check box")] {
        for kind in ["click", "double_click"] {
            let step = merged(meant("Search", "button"), &json!({ "kind": kind }));
            assert_eq!(once(step, json!({"label":label,"role":role})), "runs", "{kind} {label} {role}");
        }
    }
    let end = json!({"found":true,"element":"end","secure":false,"label":"Chart","role":"canvas","app":"Garden"});
    let drag = merged(meant("Title", "image"), &json!({"kind":"drag","x2":900,"y2":900}));
    assert_eq!(once(drag, json!({"label":"Legend","role":"image","to":end})), "runs");
    let typing = merged(meant("C9", "cell"), &json!({"kind":"type","text":"12"}));
    assert_eq!(once(typing, json!({"label":"B7","role":"cell"})), "runs");
}

/// Web chats build their message field out of nameless areas, or of one that is called something else.
#[test]
fn a_click_into_the_field_of_a_web_chat_runs() {
    for role in ["text field", "field", "text", "text area", ""] {
        for (label, real) in [("", "group"), ("Garden club", "group"), ("Type a message", "text area"), ("", "text")] {
            assert_eq!(once(meant("Type a message", role), json!({"label":label,"role":real})), "runs", "{role}");
        }
    }
}

#[test]
fn what_is_serious_by_its_own_name_asks_whatever_it_was_called() {
    for (label, role) in
        [("Send", "button"), ("Senden", "button"), ("Pay $20.00", "link"), ("Delete chat", "menu item")]
    {
        for said in ["Search", "Next", "Type a message", ""] {
            assert_eq!(once(meant(said, "button"), json!({"label":label,"role":role})), "asks", "{said} on {label}");
        }
    }
    let quiet = json!({"label":"Next","role":"button","names":["Send to all"]});
    assert_eq!(once(meant("Search", "button"), quiet), "asks");
}

/// The app may call it something that nobody can judge, and the model has just said what it is for.
#[test]
fn what_the_model_calls_serious_asks_whatever_its_own_name_is() {
    for (label, role) in [("Frobnicate", "button"), ("", "group"), ("Round button", "image"), ("Go", "hologram")] {
        for said in ["Send", "Pay now", "Delete for good"] {
            assert_eq!(once(meant(said, "button"), json!({"label":label,"role":role})), "asks", "{said} on {label}");
        }
        assert_eq!(once(meant("Next", "button"), json!({"label":label,"role":"button"})), "runs", "{label}");
    }
    // A name of a mail, a row or a field says what is in it, and not what a click does.
    for (label, role) in [("Mom", "row"), ("Invoice", "link"), ("Compose", "text area"), ("Newsletter", "check box")] {
        assert_eq!(once(meant("Send", "button"), json!({"label":label,"role":role})), "runs", "{label}");
    }
}

/// An icon that sends often has no name, and may lie over the field.
#[test]
fn after_typing_something_without_a_name_asks_also_in_place_of_the_field() {
    let mut app = App::working();
    let field = json!({"label":"Message","role":"text area"});
    let typing = merged(meant("Message", "text field"), &json!({"kind":"type","text":"See you at seven"}));
    assert_eq!(act(&mut app, "a", typing, field), "runs");
    app.done("a");
    let there = |role: &str| json!({"role":role,"context":[{"name":"Message","value":"See you at seven"},{"name":"Text","value":"x"}]});
    assert_eq!(act(&mut app, "b", meant("Message", "text field"), there("group")), "asks");
    for (said, role) in [("Message", "text field"), ("", ""), ("Emoji", "button")] {
        for real in ["group", "image", "button", "AXUnknown"] {
            let mut app = App::working();
            let typing = json!({"kind":"type","text":"See you at seven"});
            assert_eq!(act(&mut app, "a", typing, json!({"label":"Message","role":"text area"})), "runs");
            app.done("a");
            assert_eq!(act(&mut app, "b", meant(said, role), there(real)), "asks", "{said} on {real}");
        }
    }
}

#[test]
fn nothing_that_is_off_limits_became_reachable() {
    for (seen, reason) in [
        (json!({"label":"Password","role":"text field"}), "refused secure_field"),
        (json!({"label":"","role":"text field","secure":true}), "refused secure_field"),
        (json!({"label":"Next","role":"button","own":true}), "refused own_controls"),
        (json!({"label":"Firewall","role":"switch"}), "refused security_settings"),
        // The dialog that shuts down the Mac.
        (
            json!({"label":"Cancel","role":"button","app":"loginwindow","bundle":"com.apple.loginwindow"}),
            "refused security_settings",
        ),
    ] {
        for more in [json!({}), json!({"moved":true})] {
            assert_eq!(once(meant("Search", "button"), merged(seen.clone(), &more)), reason, "{seen}");
        }
    }
}

#[test]
fn a_spot_that_looks_different_gets_no_click_and_no_question() {
    for seen in
        [json!({"label":"Search","role":"button"}), json!({"label":"Send","role":"button"}), json!({"role":"group"})]
    {
        for kind in ["click", "double_click", "right_click"] {
            let step = merged(meant("Search", "button"), &json!({ "kind": kind }));
            assert_eq!(once(step, merged(seen.clone(), &json!({"moved":true}))), MOVED, "{kind} {seen}");
        }
        assert_eq!(once(meant("Search", "button"), merged(seen.clone(), &json!({"moved":7}))), MOVED, "{seen}");
        assert_ne!(once(meant("Search", "button"), merged(seen, &json!({"moved":false}))), MOVED);
    }
}

/// These have no spot, or change it themselves.
#[test]
fn keys_text_and_scrolling_do_not_depend_on_the_spot() {
    let field = json!({"label":"Note","role":"text area","moved":true});
    for step in
        [json!({"kind":"type","text":"Hi"}), json!({"kind":"key","keys":["cmd","a"]}), json!({"kind":"scroll","dy":3})]
    {
        assert_eq!(once(step.clone(), field.clone()), "runs", "{step}");
    }
}

#[test]
fn the_app_learns_which_picture_the_step_is_about() {
    let mut app = App::working();
    let effects = app.act("a", json!({"frame":1}));
    let check = find(&effects, "check_target").expect("a look");
    assert_eq!((check["frame"].as_u64(), check["display"].as_u64()), (Some(1), Some(1)));
}

/// A film, or a wheel that turns, never looks the same twice. The model has then seen the spot again and still means it.
#[test]
fn the_same_spot_is_turned_back_only_once() {
    let moved = json!({"label":"Film","role":"group","moved":true});
    let at = |x: u64| merged(meant("Film", "button"), &json!({"x":x,"y":300}));
    let mut app = App::working();
    assert_eq!(act(&mut app, "a", at(500), moved.clone()), MOVED);
    assert_eq!(act(&mut app, "b", at(505), moved.clone()), "runs");
    app.done("b");
    assert_eq!(act(&mut app, "c", at(500), moved.clone()), MOVED, "that was for one step");
    assert_eq!(act(&mut app, "d", at(700), moved.clone()), MOVED, "another place");
    assert_eq!(act(&mut app, "e", at(500), moved), MOVED, "only right after it");

    let mut app = App::working();
    let send = json!({"label":"Send","role":"button","moved":true});
    assert_eq!(act(&mut app, "a", at(500), send.clone()), MOVED);
    assert_eq!(act(&mut app, "b", at(500), send), "asks", "what is serious still needs a yes");
}

/// The person agreed to this control, and the card may have covered the spot.
#[test]
fn a_yes_counts_for_the_control_and_not_for_the_spot() {
    let send = |more: Value| merged(json!({"label":"Send","role":"button","app":"Mail"}), &more);
    let mut app = App::working();
    app.act("a", json!({}));
    let shown = find(&app.seen("a", "Send", send(json!({}))), "approval_show").expect("a question").clone();
    app.answer(&shown, true);
    assert!(has(&app.seen("a", "Send", send(json!({"moved":true}))), "perform"));

    let mut app = App::working();
    app.act("a", json!({}));
    let shown = find(&app.seen("a", "Send", send(json!({}))), "approval_show").expect("a question").clone();
    app.answer(&shown, true);
    let effects = app.seen("a", "Bold", json!({"app":"Mail"}));
    assert_eq!(results(&effects), [ended("a", "stale", "target_changed")]);
}

fn film(more: Value) -> Value {
    merged(json!({"label":"Film","role":"group","moved":true}), &more)
}

/// The app is told to click at the same place again, `ms` after the first try, with `between` in the meantime.
fn second_try(ms: u64, between: impl Fn(&mut App), there: Value) -> String {
    let mut app = App::working();
    assert_eq!(act(&mut app, "a", meant("Film", "button"), film(json!({}))), MOVED);
    between(&mut app);
    app.at(app.now + ms, json!({"event":"tick"}));
    act(&mut app, "b", meant("Film", "button"), film(there))
}

#[test]
fn the_second_try_counts_only_for_a_few_seconds() {
    assert_eq!(second_try(8_000, |_| (), json!({})), "runs");
    for late in [11_000, 30_000] {
        assert_eq!(second_try(late, |_| (), json!({})), MOVED, "{late}");
    }
}

#[test]
fn the_second_try_counts_only_for_the_control_of_the_first() {
    for other in [
        json!({"label":"Ad"}),
        json!({"element":"two"}),
        json!({"role":"button"}),
        json!({"app":"Chess"}),
        json!({"names":["Ad"]}),
    ] {
        assert_eq!(second_try(0, |_| (), other.clone()), MOVED, "{other}");
    }
}

#[test]
fn the_second_try_does_not_count_for_a_new_request() {
    let typed = |app: &mut App| drop(app.typed("something else"));
    let spoke = |app: &mut App| {
        app.send(json!({"event":"speech","state":"started"}));
        app.send(json!({"event":"speech","state":"ended"}));
    };
    assert_eq!(second_try(0, typed, json!({})), MOVED);
    assert_eq!(second_try(0, spoke, json!({})), MOVED);
}

#[test]
fn the_second_try_does_not_count_after_stop() {
    let mut app = App::working();
    assert_eq!(act(&mut app, "a", meant("Film", "button"), film(json!({}))), MOVED);
    app.event("stop");
    app.typed("please");
    app.task(2, 1, "working");
    let again = merged(meant("Film", "button"), &json!({"epoch":2}));
    assert_eq!(act(&mut app, "b", again, film(json!({}))), MOVED);
}

/// A clock in the name, a page that builds its controls anew, a model that takes long: none may hold a click up for ever.
#[test]
fn the_third_try_at_a_spot_runs_whatever_moves_there() {
    let tries = |label: &str, wait: u64, last: Value| {
        let mut app = App::working();
        let mut one = |id: &str, n: usize, there: &Value| {
            app.at(app.now + wait, json!({"event":"tick"}));
            let changing = json!({"label":format!("{label} 12:0{n}"),"element":format!("e{n}")});
            act(&mut app, id, meant("Film", "button"), film(merged(changing, there)))
        };
        [one("a", 1, &json!({})), one("b", 2, &json!({})), one("c", 3, &last)]
    };
    assert_eq!(tries("Film", 0, json!({})), [MOVED, MOVED, "runs"]);
    assert_eq!(tries("Film", 11_000, json!({})), [MOVED, MOVED, "runs"]);
    assert_eq!(tries("Film", 0, json!({"role":"button"})), [MOVED, MOVED, MOVED], "another kind");
    assert_eq!(tries("Film", 0, json!({"app":"Chess"})), [MOVED, MOVED, MOVED], "another app");
    assert_eq!(tries("Send", 0, json!({"label":"Send"})), [MOVED, MOVED, "asks"]);
}

#[test]
fn the_tries_at_a_spot_count_within_one_request() {
    let other = |n: u8| film(json!({"element":format!("e{n}")}));
    for between in ["typed", "stop", "another place", "it ran"] {
        let mut app = App::working();
        let click = |epoch: u64| merged(meant("Film", "button"), &json!({ "epoch": epoch }));
        assert_eq!(act(&mut app, "a", click(1), other(1)), MOVED);
        assert_eq!(act(&mut app, "b", click(1), other(2)), MOVED);
        let mut epoch = 1;
        let expected = match between {
            "typed" => {
                app.typed("something else");
                MOVED
            }
            "stop" => {
                app.event("stop");
                app.typed("please");
                app.task(2, 1, "working");
                epoch = 2;
                MOVED
            }
            "another place" => {
                let away = merged(click(1), &json!({"x":900,"y":900}));
                assert_eq!(act(&mut app, "c", away, other(3)), MOVED);
                "runs"
            }
            _ => {
                assert_eq!(act(&mut app, "c", click(1), other(3)), "runs");
                app.done("c");
                MOVED
            }
        };
        assert_eq!(act(&mut app, "d", click(epoch), other(4)), expected, "{between}");
    }
}

/// Some apps describe a real field as a button or a link.
#[test]
fn text_goes_onto_the_same_thing_the_second_time() {
    const BACK: &str = "stale target_changed";
    let typing = |text: &str| json!({"kind":"type","text":text,"target":{"label":"Note","role":"text field"}});
    let twice = |text: &str, first: Value, second: Value| {
        let mut app = App::working();
        let role = json!({"role":"button"});
        let one = act(&mut app, "a", typing(text), merged(role.clone(), &first));
        [one, act(&mut app, "b", typing(text), merged(role, &second))]
    };
    let bold = json!({"label":"Bold"});
    assert_eq!(twice("Hi there", bold.clone(), bold.clone()), [BACK, "runs"]);
    assert_eq!(twice("Hi\n", bold.clone(), bold.clone()), [BACK, "runs"]);
    assert_eq!(twice("Hi", bold.clone(), json!({"label":"Italic","element":"two"})), [BACK, BACK], "another one");
    assert_eq!(twice("Hi", bold.clone(), json!({"label":"Bold","role":"link"})), [BACK, BACK], "another kind");
    assert_eq!(twice("Hi", bold.clone(), json!({"label":"Bold 2"})), [BACK, "runs"], "the same with another name");
    let send = json!({"label":"Send"});
    assert_eq!(twice("Hi there", send.clone(), send.clone()), [BACK, "asks"], "a space presses it");
    assert_eq!(twice("Hi", send.clone(), send), [BACK, "runs"], "letters press nothing");

    let mut app = App::working();
    assert_eq!(act(&mut app, "a", typing("Hi"), bold.clone()), BACK);
    app.typed("something else");
    assert_eq!(act(&mut app, "b", typing("Hi"), bold), BACK, "a new request");
}

/// Text typed there would be lost, or press what has the keyboard.
#[test]
fn text_does_not_go_onto_what_takes_none() {
    let typing = |text: &str| json!({"kind":"type","text":text,"target":{"label":"Note","role":"text field"}});
    for role in ["button", "link", "check box", "radio button", "switch", "close button"] {
        for (label, text) in [("Bold", "Hi"), ("Send", "Hi"), ("Send", "See you"), ("", "Hi"), ("Bold", "Hi\n")] {
            let there = json!({"label":label,"role":role});
            assert_eq!(once(typing(text), there), "stale target_changed", "{text:?} on {role} {label:?}");
        }
    }
    assert_eq!(once(typing("Hi\n"), json!({"label":"Send","role":"button"})), "asks");
}

#[test]
fn text_goes_where_it_is_not_clear_what_lies_there() {
    let typing = json!({"kind":"type","text":"Hi","target":{"label":"Note","role":"text field"}});
    for role in ["group", "text", "web area", "canvas", "cell", "row", "pop up button", "image", "custom thing"] {
        assert_eq!(once(typing.clone(), json!({"label":"Note","role":role})), "runs", "{role}");
    }
}
