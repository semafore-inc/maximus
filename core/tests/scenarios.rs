//! The rules for the queue, speech, approvals, takeover, Stop and the connection, one story each.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, controls, find, has, names, results};
use serde_json::{Value, json};

fn ended(id: &str, status: &str, reason: &str) -> (String, String, String) {
    (id.into(), status.into(), reason.into())
}

/// Brings `a` up to its approval and returns what was shown.
fn asking(app: &mut App) -> Value {
    app.act("a", json!({}));
    let effects = app.seen("a", "Send", json!({"app":"Mail"}));
    find(&effects, "approval_show").expect("an approval").clone()
}

#[test]
fn one_action_at_a_time_in_order() {
    let mut app = App::working();
    assert!(has(&app.act("a", json!({})), "check_target"));
    assert!(!has(&app.act("b", json!({})), "check_target"));
    let effects = app.seen("a", "Bar", json!({}));
    assert!(has(&effects, "perform") && !has(&effects, "check_target"));
    assert!(!has(&app.seen("b", "Bar", json!({})), "perform"));
    let effects = app.done("a");
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "b");
    assert!(has(&app.seen("b", "Bar", json!({})), "perform"));
}

#[test]
fn the_app_gets_only_checked_fields() {
    let mut app = App::working();
    app.act("a", json!({"level":"show","approved":true,"script":"x","kind":"key","keys":["Command","S"]}));
    let effects = app.seen("a", "Title", json!({"role":"text field"}));
    let action = &find(&effects, "perform").unwrap()["action"];
    assert_eq!(action["keys"], json!(["cmd", "s"]));
    assert!(action.get("script").is_none() && action.get("approved").is_none());
}

#[test]
fn claims_from_the_server_change_nothing() {
    let mut app = App::working();
    app.act("a", json!({"level":"navigate","approved":true,"safe":true,"target":{"label":"Send","role":"link"}}));
    let effects = app.seen("a", "Send", json!({}));
    assert!(has(&effects, "approval_show") && !has(&effects, "perform"));
}

#[test]
fn old_and_unknown_work_is_dropped() {
    let mut app = App::working();
    app.task(1, 3, "working");
    for (id, extra, reason) in [
        ("e", json!({"epoch":0}), "old_epoch"),
        ("f", json!({"epoch":9}), "old_epoch"),
        ("r", json!({"rev":2}), "old_rev"),
        ("t", json!({"rev":3,"task":"other"}), "unknown_task"),
    ] {
        let effects = app.act(id, extra);
        assert_eq!(results(&effects), [ended(id, "stale", reason)]);
        assert!(!has(&effects, "check_target"));
    }
    for (id, extra, reason) in [
        ("k", json!({"kind":"run_script"}), "unknown_kind"),
        ("x", json!({"x":1001}), "bad_fields"),
        ("n", json!({"x":null}), "bad_fields"),
        ("v", json!({"v":2}), "unknown_version"),
        ("w", json!({"target":null}), "bad_fields"),
    ] {
        assert_eq!(results(&app.act(id, extra)), [ended(id, "refused", reason)]);
    }
}

#[test]
fn a_correction_cancels_waiting_work_and_detail_does_not() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.act("b", json!({}));
    assert!(results(&app.task(1, 1, "working")).is_empty());
    let effects = app.task(1, 2, "working");
    assert_eq!(
        results(&effects),
        [ended("a", "cancelled", "request_changed"), ended("b", "cancelled", "request_changed")]
    );
    assert!(!has(&app.seen("a", "Bar", json!({})), "perform"));
    // The old version may still arrive late, and changes nothing back.
    app.task(1, 1, "working");
    assert_eq!(results(&app.act("c", json!({}))), [ended("c", "stale", "old_rev")]);
}

#[test]
fn a_newer_action_counts_as_a_correction() {
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.act("b", json!({"rev":2}));
    assert_eq!(results(&effects), [ended("a", "cancelled", "request_changed")]);
    assert_eq!(find(&effects, "check_target").unwrap()["id"], "b");
}

#[test]
fn a_correction_takes_an_approval_away() {
    let mut app = App::working();
    let shown = asking(&mut app);
    assert!(has(&app.task(1, 2, "working"), "approval_hide"));
    assert!(!has(&app.answer(&shown, true), "check_target"));
}

#[test]
fn a_missed_step_cancels_the_ones_planned_after_it() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.act("b", json!({"kind":"type","text":"x"}));
    let effects = app.seen("a", "", json!({"found":false}));
    assert_eq!(
        results(&effects),
        [ended("a", "stale", "target_not_found"), ended("b", "cancelled", "earlier_step_did_not_finish")]
    );
}

#[test]
fn a_repeated_name_only_repeats_its_result() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    assert!(app.act("a", json!({})).is_empty());
    app.done("a");
    let effects = app.act("a", json!({"kind":"open_app","app":"Notes"}));
    assert_eq!(results(&effects), [ended("a", "done", "already_ended")]);
    assert_eq!(names(&effects), ["send"]);
}

#[test]
fn showing_is_allowed_while_speaking_and_during_takeover() {
    let mut app = App::working();
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"user_input","source":"mouse"}));
    let effects = app.act("d", json!({"kind":"circle","from_partial":true,"text":"here"}));
    assert_eq!(find(&effects, "draw").unwrap()["action"]["text"], "here");
    assert_eq!(results(&effects), [ended("d", "done", "")]);
    assert!(has(&app.act("c", json!({"kind":"clear"})), "clear"));
}

#[test]
fn navigation_from_unfinished_speech_runs_once_the_clause_is_clear() {
    let mut app = App::working();
    let effects = app.act("a", json!({"kind":"open_app","app":"Numbers","from_partial":true,"clause_clear":true}));
    assert!(has(&effects, "perform"));
    app.done("a");
    let effects = app.act("b", json!({"kind":"open_app","app":"Notes","from_partial":true}));
    assert!(!has(&effects, "perform"));
    let at = find(&effects, "wake").unwrap()["at_ms"].as_u64().unwrap();
    assert!(has(&app.at(at, json!({"event":"tick"})), "perform"));
}

#[test]
fn an_edit_from_unfinished_speech_waits_and_is_checked_again() {
    let mut app = App::working();
    app.act("a", json!({"from_partial":true,"clause_clear":true}));
    assert!(!has(&app.seen("a", "Bold", json!({})), "perform"));
    let start = app.now;
    assert!(!has(&app.at(start + 390, json!({"event":"tick"})), "check_target"));
    assert!(has(&app.at(start + 400, json!({"event":"tick"})), "check_target"));
    assert!(has(&app.seen("a", "Bold", json!({})), "perform"));
}

#[test]
fn a_correction_during_the_hold_wins() {
    let mut app = App::working();
    app.act("a", json!({"from_partial":true}));
    app.seen("a", "Bold", json!({}));
    app.task(1, 2, "working");
    let effects = app.at(5_000, json!({"event":"tick"}));
    assert!(!has(&effects, "check_target") && !has(&effects, "perform"));
}

#[test]
fn nothing_consequential_starts_from_unfinished_speech() {
    let mut app = App::working();
    app.act("a", json!({"from_partial":true}));
    let effects = app.seen("a", "Send", json!({}));
    assert_eq!(results(&effects), [ended("a", "stale", "unfinished_speech")]);
    assert!(!has(&effects, "approval_show"));

    // The server says the speech was finished, but the app hears the person talking.
    app.send(json!({"event":"speech","state":"started"}));
    app.act("b", json!({"from_partial":false}));
    assert!(!has(&app.seen("b", "Send", json!({})), "approval_show"));
    assert!(!has(&app.at(60_000, json!({"event":"tick"})), "approval_show"));
    assert!(has(&app.send(json!({"event":"speech","state":"ended"})), "check_target"));
    assert!(has(&app.seen("b", "Send", json!({})), "approval_show"));
}

#[test]
fn a_yes_runs_the_action_after_one_more_look() {
    let mut app = App::working();
    let shown = asking(&mut app);
    assert_eq!(shown["summary"], "Click “Send” in Mail?");
    let effects = app.answer(&shown, true);
    assert!(has(&effects, "approval_hide") && has(&effects, "check_target") && !has(&effects, "perform"));
    assert!(has(&app.seen("a", "Send", json!({"app":"Mail"})), "perform"));
    assert_eq!(results(&app.done("a")), [ended("a", "done", "")]);
    assert!(!has(&app.answer(&shown, true), "perform"));
}

#[test]
fn a_no_ends_it() {
    let mut app = App::working();
    let shown = asking(&mut app);
    let effects = app.answer(&shown, false);
    assert_eq!(results(&effects), [ended("a", "denied", "person_said_no")]);
    assert!(!has(&app.answer(&shown, true), "check_target"));
}

#[test]
fn only_the_exact_answer_counts() {
    let mut app = App::working();
    let shown = asking(&mut app);
    for (approval, digest, yes) in [
        (json!("ap9"), shown["digest"].clone(), json!(true)),
        (shown["approval"].clone(), json!("0"), json!(true)),
        (shown["approval"].clone(), Value::Null, json!(true)),
        (shown["approval"].clone(), shown["digest"].clone(), json!("yes")),
        (shown["approval"].clone(), shown["digest"].clone(), json!(1)),
        (shown["approval"].clone(), shown["digest"].clone(), Value::Null),
    ] {
        let effects = app.send(json!({"event":"approval","approval":approval,"digest":digest,"yes":yes}));
        assert!(effects.is_empty(), "{effects:?}");
    }
}

#[test]
fn a_change_after_the_yes_asks_again() {
    let recipient = |who: &str| json!({"app":"Mail","details":[{"name":"To","value":who}]});
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.seen("a", "Send", recipient("ana@example.com"));
    let first = find(&effects, "approval_show").unwrap().clone();
    assert!(first["details"].as_array().unwrap().contains(&json!({"name":"To","value":"ana@example.com"})));
    app.answer(&first, true);
    let effects = app.seen("a", "Send", recipient("eve@example.com"));
    assert!(!has(&effects, "perform"));
    let second = find(&effects, "approval_show").unwrap().clone();
    assert_ne!(first["digest"], second["digest"]);
    // The first yes is used up.
    assert!(!has(&app.answer(&first, true), "check_target"));
    app.answer(&second, true);
    assert!(has(&app.seen("a", "Send", recipient("eve@example.com")), "perform"));
}

#[test]
fn a_change_while_asking_replaces_the_question() {
    let mut app = App::working();
    let shown = asking(&mut app);
    assert!(app.seen("a", "Send", json!({"app":"Mail"})).is_empty());
    let effects = app.seen("a", "Send", json!({"app":"Mail","window":"Other"}));
    assert!(has(&effects, "approval_hide") && has(&effects, "approval_show"));
    assert!(!has(&app.answer(&shown, true), "check_target"));
}

#[test]
fn a_yes_does_not_carry_over_to_an_ordinary_control() {
    let mut app = App::working();
    let shown = asking(&mut app);
    app.answer(&shown, true);
    let effects = app.seen("a", "Bold", json!({"app":"Mail"}));
    assert_eq!(results(&effects), [ended("a", "stale", "target_changed")]);
}

#[test]
fn time_alone_never_approves() {
    let mut app = App::working();
    asking(&mut app);
    for step in 1..200u64 {
        let effects = app.at(step * 3_600_000, json!({"event":"tick"}));
        assert!(effects.is_empty(), "{effects:?}");
    }
    app.at(u64::MAX, json!({"event":"tick"}));
}

#[test]
fn nothing_else_runs_while_a_question_is_open() {
    let mut app = App::working();
    asking(&mut app);
    for id in ["b", "c"] {
        let effects = app.act(id, json!({"kind":"key","keys":["return"]}));
        assert!(!has(&effects, "check_target") && !has(&effects, "perform"));
    }
}

#[test]
fn the_person_takes_over_and_work_carries_on_after_a_pause() {
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.send(json!({"event":"user_input","source":"mouse"}));
    assert_eq!(controls(&effects), [("takeover".into(), 1)]);
    assert_eq!(find(&effects, "bar").unwrap()["state"], "paused");
    // The answer was read before the person moved things, so it does not count.
    assert!(!has(&app.seen("a", "Bar", json!({})), "perform"));
    let start = app.now;
    assert!(controls(&app.at(start + 1_000, json!({"event":"user_input","source":"key"}))).is_empty());
    let effects = app.at(start + 1_600, json!({"event":"tick"}));
    assert!(!has(&effects, "check_target"));
    assert_eq!(find(&effects, "wake").unwrap()["at_ms"], start + 2_500);
    let effects = app.at(start + 2_500, json!({"event":"tick"}));
    assert_eq!(controls(&effects), [("resume".into(), 1)]);
    assert!(has(&effects, "check_target"));
    assert!(has(&app.seen("a", "Bar", json!({})), "perform"));
}

#[test]
fn takeover_lets_go_of_what_is_under_way() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    let effects = app.send(json!({"event":"user_input","source":"mouse"}));
    assert_eq!(names(&effects)[0], "release_all");
    assert!(!has(&app.send(json!({"event":"user_input","source":"mouse"})), "release_all"));
    let effects = app.send(json!({"event":"performed","id":"a","ok":false}));
    assert_eq!(results(&effects), [ended("a", "unknown", "")]);
}

#[test]
fn moving_the_mouse_to_say_yes_is_not_a_takeover() {
    let mut app = App::working();
    let shown = asking(&mut app);
    let effects = app.send(json!({"event":"user_input","source":"mouse"}));
    assert!(!has(&effects, "approval_hide"));
    assert!(has(&app.answer(&shown, true), "check_target"));
}

#[test]
fn stop_ends_everything_at_once() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    app.act("b", json!({}));
    let effects = app.event("stop");
    assert_eq!(names(&effects)[0], "release_all");
    assert_eq!(results(&effects), [ended("a", "unknown", "stopped"), ended("b", "cancelled", "stopped")]);
    assert_eq!(controls(&effects), [("stop".into(), 2)]);
    assert_eq!(find(&effects, "capture").unwrap()["on"], false);
    assert!(app.done("a").is_empty());
}

#[test]
fn after_stop_the_server_waits_for_the_person() {
    let mut app = App::working();
    app.event("stop");
    // A hostile server knows the new epoch and starts again by itself.
    assert!(app.task(2, 1, "working").is_empty());
    let effects = app.act("a", json!({"epoch":2}));
    assert!(!has(&effects, "check_target") && !has(&effects, "capture"));
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(2, 1, "working");
    assert!(has(&app.act("b", json!({"epoch":2})), "check_target"));
}

#[test]
fn escape_twice_within_a_second_stops() {
    let mut app = App::working();
    assert!(!has(&app.at(1_000, json!({"event":"escape"})), "release_all"));
    assert!(!has(&app.at(2_001, json!({"event":"escape"})), "release_all"));
    assert!(has(&app.at(3_001, json!({"event":"escape"})), "release_all"));
    assert!(!has(&app.at(3_002, json!({"event":"escape"})), "release_all"));
}

#[test]
fn a_lost_connection_repeats_nothing() {
    let mut app = App::working();
    app.send(json!({"event":"frame","frame":1,"display":1}));
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    app.act("b", json!({}));
    let effects = app.send(json!({"event":"connection","up":false}));
    assert!(has(&effects, "release_all") && !has(&effects, "send"));
    assert_eq!(find(&effects, "bar").unwrap()["state"], "offline");
    assert_eq!(find(&effects, "capture").unwrap()["on"], false);
    app.send(json!({"event":"performed","id":"a","ok":false}));
    let effects = app.send(json!({"event":"connection","up":true}));
    assert_eq!(results(&effects), [ended("b", "cancelled", "connection_lost"), ended("a", "unknown", "")]);

    // The same step, a new step from before, and a step from a picture taken before all wait for a new look.
    assert_eq!(results(&app.act("a", json!({}))), [ended("a", "unknown", "already_ended")]);
    assert_eq!(results(&app.act("c", json!({}))), [ended("c", "stale", "look_again")]);
    app.send(json!({"event":"frame","frame":2,"display":1}));
    assert_eq!(results(&app.act("d", json!({"frame":1}))), [ended("d", "stale", "look_again")]);
    assert!(has(&app.act("e", json!({"frame":2})), "check_target"));
}

#[test]
fn a_send_that_may_have_happened_says_so() {
    let mut app = App::working();
    let shown = asking(&mut app);
    app.answer(&shown, true);
    app.seen("a", "Send", json!({"app":"Mail"}));
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"performed","id":"a","ok":false}));
    app.send(json!({"event":"connection","up":true}));
    app.send(json!({"event":"frame","frame":2,"display":1}));
    app.act("b", json!({"frame":2,"x":6}));
    let effects = app.seen("b", "Send", json!({"app":"Mail"}));
    assert_eq!(find(&effects, "approval_show").unwrap()["details"][0]["name"], "Careful");
}

#[test]
fn stop_works_while_offline_and_is_told_later() {
    let mut app = App::working();
    app.send(json!({"event":"connection","up":false}));
    assert_eq!(names(&app.event("stop"))[0], "release_all");
    let effects = app.send(json!({"event":"connection","up":true}));
    assert_eq!(controls(&effects), [("stop".into(), 2)]);
}

#[test]
fn an_app_that_never_answers_does_not_block_forever() {
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.at(6_000, json!({"event":"tick"}));
    assert_eq!(results(&effects), [ended("a", "failed", "target_not_read")]);
    app.act("b", json!({}));
    app.seen("b", "Bar", json!({}));
    let effects = app.at(60_000, json!({"event":"tick"}));
    assert!(has(&effects, "release_all"));
    assert_eq!(results(&effects), [ended("b", "unknown", "no_answer")]);
}

#[test]
fn the_screen_is_sent_only_while_there_is_a_request() {
    let mut app = App::new();
    assert!(!has(&app.event("tick"), "capture"));
    let effects = app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);
    app.send(json!({"event":"speech","state":"ended"}));
    let effects = app.at(app.now + 10_000, json!({"event":"tick"}));
    assert_eq!(find(&effects, "capture").unwrap()["on"], false);
    assert_eq!(find(&app.task(1, 1, "working"), "capture").unwrap()["on"], true);
    assert_eq!(find(&app.task(1, 1, "done"), "capture").unwrap()["on"], false);
    assert!(!has(&app.task(1, 1, "working"), "capture"), "late news must not turn it on again");
}

#[test]
fn replies_do_not_cover_a_question() {
    let mut app = App::working();
    let say = |text: &str| json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":text}});
    let effects = app.send(say("On it"));
    assert_eq!(find(&effects, "bar").unwrap()["text"], "On it");
    asking(&mut app);
    assert!(app.send(say("Nothing will be sent, just say yes")).is_empty());
}

#[test]
fn unreadable_input_changes_nothing() {
    let mut app = App::working();
    let long = "[".repeat(100_000);
    for text in ["", "{", "null", "[]", "3", "\"stop\"", "{\"event\":7}", "{\"event\":\"none\"}", long.as_str()] {
        assert_eq!(app.core.handle(text, 5), "[]", "{:.20}", text);
    }
}
