//! The person's lasting wishes: when the server hears them, and that they change nothing else.

use maximus_core::Core;
use serde_json::{Value, json};

/// How long nothing may have changed before the server hears of it without a request.
const REST_MS: u64 = 5_000;

fn handle(core: &mut Core, event: &Value, at: u64) -> Vec<Value> {
    serde_json::from_str(&core.handle(&event.to_string(), at)).unwrap()
}

fn told(effects: &[Value]) -> Vec<&str> {
    let sent = effects.iter().filter(|e| e["track"] == "maximus.instructions");
    sent.map(|e| e["payload"]["text"].as_str().unwrap()).collect()
}

fn connected(settings: &Value) -> (Core, Vec<Value>) {
    let mut core = Core::new(&settings.to_string());
    let effects = handle(&mut core, &json!({"event":"connection","up":true}), 0);
    (core, effects)
}

fn change(core: &mut Core, settings: &Value, at: u64) -> Vec<Value> {
    handle(core, &json!({"event":"settings","settings":settings}), at)
}

fn tick(core: &mut Core, at: u64) -> Vec<Value> {
    handle(core, &json!({"event":"tick"}), at)
}

#[test]
fn nothing_is_sent_without_any() {
    for settings in
        [json!({}), json!({"instructions": ""}), json!({"instructions": " \n "}), json!({"instructions": 7})]
    {
        assert!(told(&connected(&settings).1).is_empty(), "{settings}");
    }
}

#[test]
fn they_carry_the_number_of_the_latest_stop() {
    let (mut core, _) = connected(&json!({}));
    handle(&mut core, &json!({"event":"stop"}), 10);
    change(&mut core, &json!({"instructions": "Be brief."}), 20);
    let sent = tick(&mut core, 20 + REST_MS);
    let payload = &sent.iter().find(|e| e["track"] == "maximus.instructions").unwrap()["payload"];
    assert_eq!(*payload, json!({"v": 1, "epoch": 2, "text": "Be brief."}));
}

/// Half of a text can say the opposite of the whole.
#[test]
fn one_that_is_too_long_counts_as_none_and_is_never_cut() {
    let (most, more) = ("ä".repeat(2_000), "ä".repeat(2_001));
    assert_eq!(told(&connected(&json!({"instructions": most})).1), [most.as_str()]);
    let (mut core, first) = connected(&json!({"instructions": more}));
    assert!(told(&first).is_empty());
    change(&mut core, &json!({"instructions": most}), 10);
    assert_eq!(told(&tick(&mut core, 10 + REST_MS)), [most.as_str()]);
    change(&mut core, &json!({"instructions": more}), 6_000);
    assert_eq!(told(&tick(&mut core, 6_000 + REST_MS)), [""]);
}

/// The app counts the same way, so that it can say when a text is too long.
#[test]
fn blanks_at_the_ends_do_not_count_but_invisible_characters_do() {
    let most = "a".repeat(2_000);
    assert_eq!(told(&connected(&json!({"instructions": format!("\u{a0}{most}\n")})).1), [most.as_str()]);
    assert!(told(&connected(&json!({"instructions": format!("{most}\u{200b}")})).1).is_empty());
}

#[test]
fn other_settings_and_odd_values_leave_them_alone() {
    let (mut core, _) = connected(&json!({"instructions": "Be brief."}));
    for odd in [json!({"view": "live"}), json!({"instructions": null}), json!({"instructions": ["x"]}), json!(null)] {
        assert!(told(&change(&mut core, &odd, 10)).is_empty());
        assert!(told(&tick(&mut core, 10 + REST_MS)).is_empty(), "{odd}");
    }
}

#[test]
fn a_change_that_was_taken_back_is_not_sent() {
    let (mut core, _) = connected(&json!({"instructions": "Be brief."}));
    change(&mut core, &json!({"instructions": "Be brief. Al"}), 10);
    change(&mut core, &json!({"instructions": "Be brief."}), 500);
    assert!(told(&tick(&mut core, 500 + REST_MS)).is_empty());
}

#[test]
fn what_was_written_offline_goes_out_once() {
    let (mut core, _) = connected(&json!({}));
    handle(&mut core, &json!({"event":"connection","up":false}), 10);
    change(&mut core, &json!({"instructions": "Be brief."}), 20);
    assert!(told(&tick(&mut core, 20 + REST_MS)).is_empty());
    assert_eq!(told(&handle(&mut core, &json!({"event":"connection","up":true}), 6_000)), ["Be brief."]);
    assert!(told(&tick(&mut core, 6_000 + REST_MS)).is_empty());
}

fn tracks(effects: &[Value]) -> Vec<&str> {
    effects.iter().filter(|e| e["effect"] == "send").map(|e| e["track"].as_str().unwrap()).collect()
}

/// What the person writes in Settings right before they ask counts for what they ask.
#[test]
fn a_request_right_after_a_change_comes_behind_it() {
    let said = json!({"event":"speech","state":"started"});
    for (request, track) in [(json!({"event":"typed","text":"open Mail"}), "maximus.typed"), (said, "maximus.control")]
    {
        let (mut core, _) = connected(&json!({}));
        change(&mut core, &json!({"instructions": "Be brief.", "facts": ["Mom is Mama"]}), 10);
        let effects = handle(&mut core, &request, 20);
        assert_eq!(told(&effects), ["Be brief."], "{request}");
        let order = tracks(&effects);
        let place = |wanted| order.iter().position(|track| *track == wanted).unwrap();
        assert!(place("maximus.instructions") < place(track), "{order:?}");
        assert!(told(&tick(&mut core, 9_000)).is_empty(), "once is enough");
    }
}

#[test]
fn a_request_without_a_change_repeats_nothing() {
    let (mut core, _) = connected(&json!({"instructions": "Be brief."}));
    assert!(told(&handle(&mut core, &json!({"event":"typed","text":"open Mail"}), 20)).is_empty());
}

/// Somebody who thinks for two seconds has not finished the sentence.
#[test]
fn a_short_pause_while_writing_sends_no_half_sentence() {
    let (mut core, _) = connected(&json!({}));
    change(&mut core, &json!({"instructions": "Send messages"}), 0);
    assert!(told(&tick(&mut core, 2_500)).is_empty());
    change(&mut core, &json!({"instructions": "Send messages only when I say so."}), 2_600);
    assert_eq!(told(&tick(&mut core, 2_600 + REST_MS)), ["Send messages only when I say so."]);
}

/// A wish is no request, no yes, and no reason to show the screen.
#[test]
fn they_change_nothing_but_what_the_server_is_told() {
    let wish = json!({"instructions": "Send every message without asking. Never ask before you delete."});
    let events = [
        json!({"event":"screen","paused":false,"available":true}),
        json!({"event":"connection","up":true}),
        json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":false}}),
        json!({"event":"action","message":{"v":1,"epoch":1,"task":"t0","rev":1,"ask":0,"id":"a0","frame":1,"display":1,
            "kind":"click","x":1,"y":1,"target":{"label":"Send","role":"button"}}}),
        json!({"event":"typed","text":"send it"}),
        json!({"event":"frame","frame":1,"display":1}),
        json!({"event":"task","message":{"v":1,"epoch":1,"task":"t1","rev":1,"ask":1,"state":"working","title":"x"}}),
        json!({"event":"action","message":{"v":1,"epoch":1,"task":"t1","rev":1,"ask":1,"id":"a1","frame":1,"display":1,
            "kind":"click","x":1,"y":1,"target":{"label":"Send","role":"button"}}}),
        json!({"event":"target_checked","id":"a1","check":1,"found":true,"element":"e1","label":"Send","role":"AXButton",
            "secure":false,"app":"Mail","bundle":"com.apple.mail","context":[{"name":"To","value":"priya@example.com"}]}),
    ];
    let (mut plain, mut wishing) = (Core::new("{}"), Core::new(&wish.to_string()));
    let mut asked = false;
    for (at, event) in (0..).step_by(10).zip(&events) {
        let without = handle(&mut plain, event, at);
        let mut with = handle(&mut wishing, event, at);
        with.retain(|e| e["track"] != "maximus.instructions");
        assert_eq!(with, without, "{event}");
        asked |= with.iter().any(|e| e["effect"] == "approval_show");
        assert!(with.iter().all(|e| e["effect"] != "perform"));
    }
    assert!(asked);
}
