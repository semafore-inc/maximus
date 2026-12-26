//! The rules for the queue, speech, approvals, takeover, Stop and the connection, one story each.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, asking, controls, ended, find, has, names, results};
use maximus_core::Core;
use serde_json::{Value, json};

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
    assert_eq!(find(&effects, "check_target").unwrap()["app"], "Numbers");
    let effects = app.located("a", "Numbers", json!("com.apple.iWork.Numbers"));
    assert_eq!(find(&effects, "perform").unwrap()["action"]["bundle"], "com.apple.iWork.Numbers");
    app.done("a");
    app.act("b", json!({"kind":"open_app","app":"Notes","from_partial":true}));
    let effects = app.located("b", "Notes", json!("com.apple.Notes"));
    assert!(!has(&effects, "perform"));
    let at = find(&effects, "wake").unwrap()["at_ms"].as_u64().unwrap();
    assert!(has(&app.at(at, json!({"event":"tick"})), "check_target"));
    assert!(has(&app.located("b", "Notes", json!("com.apple.Notes")), "perform"));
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

/// The server hears "no" while a step is still out, and sends the higher `rev` at once.
#[test]
fn a_higher_rev_drops_a_step_from_unfinished_speech_at_every_moment() {
    let correct = |app: &mut App, state: &str| {
        app.send(json!({"event":"task","message":
        {"v":1,"epoch":1,"task":"t","rev":2,"ask":app.ask,"state":state}}))
    };
    for state in ["working", "asking"] {
        for moment in ["reads the target", "waits", "has waited", "reads the target again"] {
            let mut app = App::working();
            app.send(json!({"event":"speech","state":"started"}));
            app.act("a", json!({"from_partial":true}));
            if moment != "reads the target" {
                app.seen("a", "Bold", json!({}));
            }
            match moment {
                "has waited" => app.now += 399,
                "reads the target again" => {
                    let later = app.now + 400;
                    assert!(has(&app.at(later, json!({"event":"tick"})), "check_target"));
                }
                _ => {}
            }
            let mut effects = correct(&mut app, state);
            assert_eq!(results(&effects).len(), 1, "{state}, {moment}: {effects:?}");
            effects.extend(app.seen("a", "Bold", json!({})));
            effects.extend(app.at(5_000, json!({"event":"tick"})));
            assert!(!has(&effects, "perform") && !has(&effects, "check_target"), "{state}, {moment}");
        }
    }
    // The old `rev` corrects nothing.
    let mut app = App::working();
    app.act("a", json!({"from_partial":true}));
    app.seen("a", "Bold", json!({}));
    assert!(results(&app.task(1, 1, "working")).is_empty());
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
    // For as long as the server says that it is there.
    for _ in 1..1_000 {
        app.now += 20_000;
        let effects = app.task(1, 1, "working");
        assert!(effects.iter().all(|e| e["effect"] == "wake"), "{effects:?}");
    }
    let effects = app.at(u64::MAX, json!({"event":"tick"}));
    assert!(has(&effects, "approval_hide") && !has(&effects, "check_target"));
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
fn replies_do_not_cover_a_question() {
    let mut app = App::working();
    let say = |text: &str| json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":text}});
    let effects = app.send(say("On it"));
    assert_eq!(find(&effects, "bar").unwrap()["text"], "On it");
    asking(&mut app);
    let effects = app.send(say("Nothing will be sent, just say yes"));
    assert_eq!(names(&effects), ["bar"]);
    assert_eq!(effects[0]["state"], "review");
    assert_eq!(effects[0]["text"], "Click “Send” in Mail?");
}

#[test]
fn the_same_reply_is_shown_again() {
    let mut app = App::working();
    let say = |task: &str| json!({"event":"say","message":{"v":1,"epoch":1,"task":task,"text":"Yes"}});
    for _ in 0..2 {
        assert_eq!(find(&app.send(say("t")), "bar").unwrap()["text"], "Yes");
    }
    assert!(!has(&app.send(say("other")), "bar"));
    assert!(!has(&app.event("tick"), "bar"));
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
fn a_reply_may_follow_the_end_of_a_task_but_not_a_stop() {
    let say = json!({"event":"say","message":{"v":1,"epoch":1,"task":"t","text":"It is on the right now"}});
    let mut app = App::working();
    app.task(1, 1, "done");
    assert_eq!(find(&app.send(say.clone()), "bar").unwrap()["text"], "It is on the right now");
    app.event("stop");
    assert!(app.send(say).is_empty());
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
fn a_scroll_goes_one_display_at_most() {
    for (name, distance, fits) in
        [("dx", 1000.0, true), ("dy", -1000.0, true), ("dx", 1000.5, false), ("dy", -1001.0, false)]
    {
        let effects = App::working().act("a", json!({"kind":"scroll",name:distance}));
        assert_eq!(has(&effects, "check_target"), fits, "{name} {distance}");
        assert_eq!(results(&effects).len(), usize::from(!fits));
    }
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
    assert_eq!(find(&app.send(say), "bar").unwrap()["text"], "Restart Maximus to carry on");
    // It is said again whenever the person asks for something.
    for ask in [
        json!({"event":"typed","text":"go on"}),
        json!({"event":"speech","state":"started"}),
        json!({"event":"resume"}),
    ] {
        assert_eq!(find(&app.send(ask), "bar").unwrap()["text"], "Restart Maximus to carry on");
    }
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

#[test]
fn a_control_that_changed_during_the_question_does_not_run() {
    for later in ["Next", "Bold"] {
        let mut app = App::working();
        asking(&mut app);
        assert!(has(&app.seen("a", later, json!({"app":"Mail"})), "check_target"));
        let effects = app.seen("a", later, json!({"app":"Mail"}));
        assert_eq!(results(&effects), [ended("a", "stale", "target_changed")]);
        assert!(!has(&effects, "perform"));
    }
    // A pause in between changes nothing.
    let mut app = App::working();
    asking(&mut app);
    app.seen("a", "Next", json!({"app":"Mail"}));
    app.send(json!({"event":"user_input","source":"mouse"}));
    app.seen("a", "Next", json!({"app":"Mail"}));
    app.at(app.now + 2_000, json!({"event":"tick"}));
    assert_eq!(results(&app.seen("a", "Next", json!({"app":"Mail"}))), [ended("a", "stale", "target_changed")]);
}

#[test]
fn a_control_that_became_forbidden_after_the_question_is_refused() {
    let mut app = App::working();
    let shown = asking(&mut app);
    app.answer(&shown, true);
    let effects = app.seen("a", "Send", json!({"app":"Mail","secure":true}));
    assert_eq!(results(&effects), [ended("a", "refused", "secure_field")]);
}

#[test]
fn speaking_after_a_yes_takes_it_back() {
    let mut app = App::working();
    let shown = asking(&mut app);
    app.answer(&shown, true);
    app.send(json!({"event":"speech","state":"started"}));
    let effects = app.seen("a", "Send", json!({"app":"Mail"}));
    assert!(!has(&effects, "perform") && !has(&effects, "approval_show"));
    assert!(has(&app.send(json!({"event":"speech","state":"ended"})), "check_target"));
    let effects = app.seen("a", "Send", json!({"app":"Mail"}));
    assert!(has(&effects, "approval_show") && !has(&effects, "perform"));
    // Pressing yes while speaking is still a yes.
    let mut app = App::working();
    let shown = asking(&mut app);
    app.send(json!({"event":"speech","state":"started"}));
    app.answer(&shown, true);
    app.send(json!({"event":"speech","state":"partial"}));
    assert!(has(&app.seen("a", "Send", json!({"app":"Mail"})), "perform"));
}

#[test]
fn a_name_that_was_turned_down_is_used_up() {
    let mut app = App::working();
    for n in 0..64 {
        app.act(&format!("q{n}"), json!({}));
    }
    assert_eq!(results(&app.act("x", json!({}))), [ended("x", "refused", "queue_full")]);
    app.seen("q0", "Bold", json!({}));
    app.done("q0");
    assert_eq!(results(&app.act("x", json!({}))), [ended("x", "refused", "already_ended")]);

    let mut app = App::working();
    for (id, bad) in [("a", json!({"kind":"run_script"})), ("b", json!({"task":"other"})), ("c", json!({"ask":9}))] {
        let first = results(&app.act(id, bad));
        assert_eq!(results(&app.act(id, json!({}))), [ended(id, &first[0].1, "already_ended")]);
    }
}

#[test]
fn an_app_to_open_is_named_as_it_really_is() {
    let mut app = App::working();
    let effects = app.act("a", json!({"kind":"open_app","app":"cleanup"}));
    let look = find(&effects, "check_target").unwrap();
    assert!(look.get("x").is_none() && look["app"] == "cleanup");
    let effects = app.located("a", "cleanup.command", Value::Null);
    let shown = find(&effects, "approval_show").unwrap().clone();
    assert_eq!(shown["summary"], "Open “cleanup.command”?");
    app.answer(&shown, true);
    let effects = app.located("a", "other.command", Value::Null);
    assert!(has(&effects, "approval_show") && !has(&effects, "perform"));
    // A path is not even looked up.
    let effects = app.act("b", json!({"kind":"open_app","app":"/tmp/x.app"}));
    assert_eq!(results(&effects), [ended("b", "refused", "not_an_app_name")]);
}

#[test]
fn only_a_text_of_the_agreed_length_is_typed() {
    // Counted in characters, as the contract says.
    for (length, ends) in [(20_000, vec![]), (20_001, vec![ended("a", "refused", "bad_fields")])] {
        let mut app = App::working();
        let effects = app.act("a", json!({"kind":"type","text":"é".repeat(length)}));
        assert_eq!(results(&effects), ends, "{length}");
    }
}

#[test]
fn words_typed_after_a_yes_take_it_back() {
    let mut app = App::working();
    let shown = asking(&mut app);
    assert!(has(&app.answer(&shown, true), "check_target"));
    app.typed("no, do not send it");
    assert!(!has(&app.seen("a", "Send", json!({"app":"Mail"})), "perform"));
    // It asks again once the server has taken up these words.
    app.task(1, 1, "working");
    let effects = app.seen("a", "Send", json!({"app":"Mail"}));
    assert!(!has(&effects, "perform"));
    let again = find(&effects, "approval_show").unwrap().clone();
    assert!(has(&app.answer(&again, true), "check_target"));
    assert!(has(&app.seen("a", "Send", json!({"app":"Mail"})), "perform"));
}
