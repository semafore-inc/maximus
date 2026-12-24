//! The rules for the queue, speech, approvals, takeover, Stop and the connection, one story each.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, controls, find, has, names, results};
use maximus_core::Core;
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
    assert!(app.act("a", json!({})).is_empty(), "while it is being checked");
    app.seen("a", "Bar", json!({}));
    assert!(app.act("a", json!({})).is_empty(), "while it runs");
    assert!(!has(&app.done("a"), "check_target"), "a copy was waiting");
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
    let recipient = |who: &str| json!({"app":"Mail","context":[{"name":"To","value":who}]});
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
    assert!(has(&effects, "approval_hide") && has(&effects, "check_target") && !has(&effects, "perform"));
    assert!(has(&app.seen("a", "Send", json!({"app":"Mail","window":"Other"})), "approval_show"));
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
    // A hostile server knows the new epoch and starts again by itself. Words that were under way do not count.
    app.send(json!({"event":"speech","state":"partial"}));
    app.send(json!({"event":"speech","state":"ended"}));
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
    let effects = app.send(json!({"event":"connection","up":true,"resume":"pass"}));
    let hello = json!({"v":1,"epoch":1,"resume":"pass","waiting":["b","a"]});
    assert_eq!(find(&effects, "send").unwrap(), &json!({"effect":"send","track":"maximus.hello","payload":hello}));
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
    assert!(!has(&app.task(1, 1, "working"), "capture"), "the request had closed");
    assert_eq!(find(&app.typed("please"), "capture").unwrap()["on"], true);
    app.task(1, 1, "working");
    app.send(json!({"event":"connection","up":true}));
    assert_eq!(find(&app.task(1, 1, "done"), "capture").unwrap()["on"], false);
    assert!(!has(&app.task(1, 1, "working"), "capture"), "late news must not turn it on again");
    assert!(!has(&app.task(1, 2, "working"), "capture"), "the server cannot open a request");
    assert_eq!(find(&app.typed("more"), "capture").unwrap()["on"], true);
    app.task(1, 1, "working");
    assert!(has(&app.act("a", json!({})), "check_target"), "the person asked for more of the same");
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

#[test]
fn a_changed_question_during_takeover_waits_for_the_person() {
    let mut app = App::working();
    asking(&mut app);
    app.send(json!({"event":"user_input","source":"mouse"}));
    let effects = app.seen("a", "Bold", json!({"app":"Mail"}));
    assert!(has(&effects, "approval_hide"));
    assert!(!has(&effects, "perform") && !has(&effects, "check_target"));
}

#[test]
fn an_answer_to_an_older_look_does_not_count() {
    let mut app = App::working();
    let effects = app.act("a", json!({}));
    let first = find(&effects, "check_target").unwrap()["check"].clone();
    let effects = app.seen("a", "Send", json!({"app":"Mail","check":first}));
    let shown = find(&effects, "approval_show").unwrap().clone();
    let effects = app.answer(&shown, true);
    let second = find(&effects, "check_target").unwrap()["check"].clone();
    assert_ne!(first, second);
    for old in [first, json!(0), Value::Null, json!("2"), json!(2.5)] {
        assert!(app.seen("a", "Send", json!({"app":"Mail","check":old})).is_empty(), "{old}");
    }
    assert!(has(&app.seen("a", "Send", json!({"app":"Mail","check":second})), "perform"));
}

#[test]
fn the_epoch_is_told_first_and_when_it_changes() {
    let mut app = App::new();
    assert_eq!(app.event("tick")[0], json!({"effect":"epoch","epoch":1}));
    assert!(!has(&app.typed("please"), "epoch"));
    let told = names(&app.event("stop"));
    assert_eq!(told[..3], ["release_all", "epoch", "send"]);
    let mut fresh = App::new();
    assert_eq!(names(&fresh.event("stop"))[..2], ["release_all", "epoch"]);
}

#[test]
fn typing_opens_a_request_and_clearing_memory_does_not() {
    let mut app = App::new();
    app.event("clear_memory");
    app.task(1, 1, "working");
    assert_eq!(results(&app.act("a", json!({}))), [ended("a", "stale", "no_request")]);
    assert!(!has(&app.typed("  "), "send"));
    let effects = app.typed("use blue");
    let payload = json!({"v":1,"epoch":1,"ask":1,"text":"use blue"});
    assert_eq!(find(&effects, "send").unwrap(), &json!({"effect":"send","track":"maximus.typed","payload":payload}));
    assert_eq!(find(&effects, "capture").unwrap()["on"], true);
}

#[test]
fn a_finished_task_closes_the_request_unless_the_person_is_speaking() {
    let mut app = App::working();
    app.task(1, 1, "done");
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t2","rev":1,"ask":app.ask,"state":"working"}}));
    assert_eq!(results(&app.act("a", json!({"task":"t2"}))), [ended("a", "stale", "no_request")]);

    let mut app = App::working();
    app.send(json!({"event":"speech","state":"started"}));
    // Sent before the server heard the new words, so it repeats the older number.
    app.ask = 1;
    app.task(1, 1, "done");
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(1, 1, "done");
    app.ask = 2;
    app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t2","rev":1,"ask":app.ask,"state":"working"}}));
    assert!(has(&app.act("a", json!({"task":"t2"})), "check_target"), "the new words were a new request");
}

#[test]
fn a_reply_may_follow_the_end_of_a_task_but_not_a_stop() {
    let say = json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"It is on the right now"}});
    let mut app = App::working();
    app.task(1, 1, "done");
    assert_eq!(find(&app.send(say.clone()), "bar").unwrap()["text"], "It is on the right now");
    app.event("stop");
    assert!(app.send(say).is_empty());
}

#[test]
fn a_server_that_forgot_starts_clean() {
    let mut app = App::working();
    let shown = asking(&mut app);
    let ready = |resumed: Value| json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":resumed}});
    assert!(!has(&app.send(ready(json!(true))), "approval_hide"));
    let effects = app.send(ready(json!(false)));
    assert!(has(&effects, "approval_hide"));
    assert_eq!(results(&effects), [ended("a", "cancelled", "not_resumed")]);
    assert!(!has(&app.answer(&shown, true), "check_target"));
    app.task(1, 5, "working");
    assert_eq!(results(&app.act("b", json!({"rev":5}))), [ended("b", "stale", "unknown_task")]);
}

#[test]
fn coming_back_does_not_open_a_request() {
    let mut app = App::new();
    app.send(json!({"event":"connection","up":true}));
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true}}));
    app.task(1, 1, "working");
    assert!(!has(&app.act("a", json!({})), "check_target"));
}

#[test]
fn a_connection_that_replaces_another_counts_as_a_loss() {
    let mut app = App::new();
    app.send(json!({"event":"connection","up":true}));
    app.typed("please");
    app.task(1, 1, "working");
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    let effects = app.send(json!({"event":"connection","up":true}));
    assert_eq!(names(&effects)[0], "release_all");
    assert_eq!(find(&effects, "send").unwrap()["payload"]["waiting"], json!(["a"]));
    assert_eq!(results(&app.act("b", json!({}))), [ended("b", "stale", "look_again")]);
}

#[test]
fn part_of_a_step_makes_it_unknown() {
    for (ok, partial, status) in [(false, true, "unknown"), (true, true, "unknown"), (false, false, "failed")] {
        let mut app = App::working();
        app.act("a", json!({}));
        app.seen("a", "Bar", json!({}));
        let effects = app.send(json!({"event":"performed","id":"a","ok":ok,"partial":partial}));
        assert_eq!(results(&effects)[0].1, status);
    }
}

#[test]
fn an_approval_says_what_could_not_be_read() {
    let mut app = App::working();
    let shown = asking(&mut app);
    assert!(shown["details"].as_array().unwrap().iter().any(|d| d["name"] == "Not read"));
    // Half a list must not look like a whole one.
    let half = json!({"app":"Mail","window":"W","context":[{"name":"To","value":"a"},{"name":"Cc"}]});
    app.seen("a", "Send", half.clone());
    let effects = app.seen("a", "Send", half);
    let shown = find(&effects, "approval_show").unwrap();
    assert!(shown["details"].as_array().unwrap().iter().any(|d| d["name"] == "Not read"));
}

#[test]
fn moving_a_boundary_in_the_context_changes_the_digest() {
    let digest = |context: Value| {
        let mut app = App::working();
        app.act("a", json!({}));
        let effects = app.seen("a", "Send", json!({"app":"Mail","context":context}));
        find(&effects, "approval_show").unwrap()["digest"].clone()
    };
    let one = digest(json!([{"name":"To","value":"ab"}]));
    for other in [
        json!([{"name":"Toa","value":"b"}]),
        json!([{"name":"To","value":"a"},{"name":"","value":"b"}]),
        json!([{"name":"To\",\"value","value":"ab"}]),
        json!([]),
    ] {
        assert_ne!(one, digest(other));
    }
}

#[test]
fn more_than_anyone_could_review_is_refused() {
    let many: Vec<Value> = (0..201).map(|n| json!({"name":"To","value":n.to_string()})).collect();
    for context in [json!(many), json!([{"name":"Body","value":"\u{1F600}".repeat(200_001)}])] {
        let mut app = App::working();
        app.act("a", json!({}));
        let effects = app.seen("a", "Send", json!({"app":"Mail","context":context}));
        assert_eq!(results(&effects), [ended("a", "refused", "too_much_to_review")]);
        app.act("b", json!({}));
        assert!(has(&app.seen("b", "Bar", json!({"context":context})), "perform"), "nothing to approve here");
    }
}

#[test]
fn an_approval_names_a_scroll() {
    let mut app = App::working();
    app.act("a", json!({"kind":"scroll","dy":3}));
    let effects = app.seen("a", "Items", json!({"role":"list","app":""}));
    assert_eq!(find(&effects, "approval_show").unwrap()["summary"], "Scroll “Items” in an unknown app?");
}

#[test]
fn a_takeover_ends_for_the_server_when_the_connection_drops() {
    let mut app = App::working();
    app.act("a", json!({}));
    assert_eq!(controls(&app.send(json!({"event":"user_input","source":"mouse"}))), [("takeover".into(), 1)]);
    app.send(json!({"event":"connection","up":false}));
    let effects = app.at(app.now + 10_000, json!({"event":"connection","up":true}));
    assert_eq!(controls(&effects), [("resume".into(), 1)]);
}

#[test]
fn a_changed_recipient_is_noticed_beside_an_unreadable_entry() {
    let context =
        |who: &str| json!({"app":"Mail","context":[{"name":"To","value":who},{"name":"Attachment","value":null}]});
    let mut app = App::working();
    app.act("a", json!({}));
    let effects = app.seen("a", "Send", context("ana"));
    let shown = find(&effects, "approval_show").unwrap().clone();
    app.answer(&shown, true);
    assert!(!has(&app.seen("a", "Send", context("eve")), "perform"));
}

#[test]
fn an_unanswered_request_waits_until_the_person_stops_speaking() {
    let mut app = App::new();
    let effects = app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(controls_named(&effects, "asked"), 1);
    assert!(!has(&app.at(60_000, json!({"event":"tick"})), "capture"));
    app.at(60_001, json!({"event":"speech","state":"ended"}));
    assert!(!has(&app.at(70_000, json!({"event":"tick"})), "capture"));
    assert_eq!(find(&app.at(70_001, json!({"event":"tick"})), "capture").unwrap()["on"], false);
}

#[test]
fn a_look_that_is_only_answered_without_its_number_times_out() {
    let mut app = App::working();
    app.act("a", json!({}));
    let start = app.now;
    assert!(app.seen("a", "Bar", json!({"check":null})).is_empty());
    let effects = app.at(start + 5_000, json!({"event":"tick"}));
    assert_eq!(results(&effects), [ended("a", "failed", "target_not_read")]);
}

#[test]
fn a_change_while_asking_needs_the_number_of_the_latest_look() {
    let mut app = App::working();
    asking(&mut app);
    let changed = |check: Value| json!({"app":"Mail","window":"Other","check":check});
    assert!(app.seen("a", "Send", changed(json!(0))).is_empty());
    assert!(app.seen("a", "Send", changed(Value::Null)).is_empty());
    assert!(has(&app.seen("a", "Send", changed(json!(app.check))), "approval_hide"));
}

fn screen_goes_off(effects: &[Value]) -> bool {
    find(effects, "capture").is_some_and(|c| c["on"] == false)
}

#[test]
fn a_server_that_goes_silent_loses_the_request() {
    let mut app = App::working();
    app.act("a", json!({}));
    app.seen("a", "Bar", json!({}));
    app.done("a");
    let heard = app.now - 2;
    assert!(!has(&app.at(heard + 59_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(heard + 60_000, json!({"event":"tick"}))));
    assert_eq!(results(&app.act("b", json!({}))), [ended("b", "stale", "no_request")]);
}

#[test]
fn any_readable_message_shows_that_the_server_is_there() {
    let task = json!({"v":1,"epoch":1,"task":"t","rev":1,"state":"working"});
    let say = json!({"v":1,"epoch":1,"task":"t","text":"Still looking"});
    let draw = json!({"v":1,"epoch":1,"task":"t","rev":1,"id":"d","frame":1,"display":1,"kind":"clear"});
    for (name, good) in [("task", task), ("say", say), ("action", draw)] {
        let news = |change: Value| json!({"event":name,"message":common::merged(good.clone(), &change)});
        let mut app = App::working();
        let start = app.now;
        app.at(start + 50_000, news(json!({})));
        assert!(!has(&app.at(start + 109_999, json!({"event":"tick"})), "capture"), "{name}");
        assert!(screen_goes_off(&app.at(start + 110_000, json!({"event":"tick"}))), "{name}");

        for bad in [json!({"epoch":2}), json!({"epoch":0}), json!({"v":2}), json!({"task":7})] {
            let mut app = App::working();
            let start = app.now;
            app.at(start + 50_000, news(bad.clone()));
            assert!(screen_goes_off(&app.at(start + 60_000, json!({"event":"tick"}))), "{name} {bad}");
        }
    }
}

#[test]
fn silence_does_not_count_while_a_question_is_open() {
    let mut app = App::working();
    let start = app.now;
    app.act("a", json!({}));
    app.at(start + 10_001, json!({"event":"tick"}));
    app.at(start + 20_001, json!({"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":1,"state":"asking"}}));
    app.act("b", json!({}));
    // `b` arrived last. Ten seconds pass, then a question stands for an hour.
    let heard = app.now;
    app.at(heard + 4_000, json!({"event":"tick"}));
    let effects = app.seen("b", "Send", json!({"app":"Mail"}));
    let shown = find(&effects, "approval_show").unwrap().clone();
    let asked_at = app.now;
    assert!(app.at(asked_at + 3_600_000, json!({"event":"tick"})).is_empty());
    let effects = app.answer(&shown, false);
    assert!(!has(&effects, "capture"));
    let left = 60_000 - (asked_at - heard);
    let answered = app.now;
    assert!(!has(&app.at(answered + left - 1, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(answered + left, json!({"event":"tick"}))));
}

#[test]
fn silence_does_not_count_while_the_person_speaks_or_works() {
    let mut app = App::working();
    let heard = app.now;
    app.at(heard + 30_000, json!({"event":"speech","state":"partial"}));
    assert!(!has(&app.at(heard + 500_000, json!({"event":"tick"})), "capture"));
    app.at(heard + 500_000, json!({"event":"speech","state":"ended"}));
    // Half of the time is left. The person then uses the mouse for a minute, and pauses.
    for second in 500..=560 {
        let effects = app.at(heard + second * 1_000, json!({"event":"user_input","source":"mouse"}));
        assert!(!has(&effects, "capture"));
    }
    let paused = heard + 561_500;
    assert_eq!(controls(&app.at(paused, json!({"event":"tick"}))), [("resume".into(), 1)]);
    assert!(!has(&app.at(paused + 29_999, json!({"event":"tick"})), "capture"));
    assert!(screen_goes_off(&app.at(paused + 30_000, json!({"event":"tick"}))));
}

#[test]
fn a_new_request_and_a_new_connection_start_the_silence_again() {
    for event in
        [json!({"event":"typed","text":"more"}), json!({"event":"resume"}), json!({"event":"connection","up":true})]
    {
        let mut app = App::working();
        let start = app.now;
        app.at(start + 50_000, event.clone());
        app.task(1, 1, "working");
        assert!(!has(&app.at(start + 100_000, json!({"event":"tick"})), "capture"), "{event}");
    }
}

#[test]
fn the_wait_for_a_silent_server_can_be_set() {
    let mut app = App::working();
    app.send(json!({"event":"settings","settings":{"request_idle_ms":25_000}}));
    let start = app.now;
    assert!(screen_goes_off(&app.at(start + 25_000, json!({"event":"tick"}))));
}

#[test]
fn the_core_asks_to_be_woken_when_the_silence_is_too_long() {
    let mut app = App::working();
    let start = app.now;
    assert!(screen_goes_off(&app.wait()));
    assert_eq!(app.now, start + 60_000);
}

#[test]
fn used_up_names_refuse_new_work_and_say_so() {
    let mut app = App::new();
    app.core = Core::new("{}").with_name_limit(2);
    app.typed("please");
    app.task(1, 1, "working");
    app.act("a", json!({}));
    let effects = app.act("d", json!({"kind":"note","text":"n"}));
    assert_eq!(find(&effects, "bar").unwrap()["text"], "Restart Maximus to carry on");

    // What was accepted before still runs, once. Nothing new does, and no name is forgotten.
    assert!(has(&app.seen("a", "Bar", json!({})), "perform"));
    app.done("a");
    for id in ["b", "c"] {
        for extra in [json!({}), json!({"kind":"note","text":"n"}), json!({"kind":"open_app","app":"Notes"})] {
            let effects = app.act(id, extra);
            assert_eq!(results(&effects), [ended(id, "refused", "too_many_actions")]);
            assert!(!has(&effects, "check_target") && !has(&effects, "perform") && !has(&effects, "draw"));
        }
    }
    assert_eq!(results(&app.act("a", json!({}))), [ended("a", "done", "already_ended")]);

    // Neither a reply nor Stop hides it, but a question and a lost connection come first.
    let say = json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"All good"}});
    assert!(!has(&app.send(say), "bar"));
    assert_eq!(find(&app.event("stop"), "bar").unwrap()["text"], "Restart Maximus to carry on");
    assert_eq!(find(&app.send(json!({"event":"connection","up":false})), "bar").unwrap()["state"], "offline");
}

#[test]
fn a_question_is_still_readable_when_the_names_are_used_up() {
    let mut app = App::new();
    app.core = Core::new("{}").with_name_limit(1);
    app.typed("please");
    app.task(1, 1, "working");
    let shown = asking(&mut app);
    let effects = app.answer(&shown, false);
    assert_eq!(shown["summary"], "Click “Send” in Mail?");
    assert_eq!(find(&effects, "bar").unwrap()["text"], "Restart Maximus to carry on");
}

fn controls_named(effects: &[Value], name: &str) -> usize {
    controls(effects).iter().filter(|(event, _)| event == name).count()
}
