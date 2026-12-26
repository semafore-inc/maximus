//! The server judged what a step does, and what it judged. The core only compares that with what is really there.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged, results};
use serde_json::{Value, json};

/// A chat with a message that is ready to go.
fn chat() -> Value {
    json!({"label":"Send","role":"button","app":"WhatsApp","window":"Mom",
        "fields":[{"name":"Message","value":"Hi"}],"files":[]})
}

fn on_chat() -> Value {
    json!({"label":"Send","role":"button","window":"Mom","files":[],"fields":[{"name":"Message","value":"Hi"}]})
}

fn intent(effect: &str, asked: bool, on: &Value) -> Value {
    json!({"intent":{"effect":effect,"asked":asked,"on":on}})
}

/// `run`, `ask`, or the reason why not.
fn outcome(effects: &[Value]) -> String {
    match () {
        () if has(effects, "perform") => "run".to_owned(),
        () if has(effects, "approval_show") => "ask".to_owned(),
        () => results(effects).first().map_or("nothing".to_owned(), |(_, _, reason)| reason.clone()),
    }
}

/// A judgement that the person asked for something counts only with an open permit for the same effect.
fn permitted(app: &mut App, id: &str, action: &Value) -> Value {
    let effect = if action["intent"]["effect"] == "delete" { "delete" } else { "send" };
    let permit = json!({"v":1,"epoch":1,"ask":app.ask,"id":id,"effect":effect,"to":"please","what":"please"});
    app.send(json!({"event":"permit","message":permit}));
    merged(action.clone(), &json!({ "permit": id }))
}

fn step(app: &mut App, id: &str, action: &Value, seen: &Value) -> String {
    let action = permitted(app, id, action);
    app.act(id, action);
    outcome(&app.seen(id, "", seen.clone()))
}

fn once(action: &Value, seen: &Value) -> String {
    step(&mut App::working(), "a", action, seen)
}

/// The step was judged on the chat above, and this is there instead.
fn sending(changed: Value) -> String {
    once(&intent("send", true, &on_chat()), &merged(chat(), &changed))
}

#[test]
fn what_was_asked_for_runs_and_the_rest_asks_once() {
    let judged = |effect, asked| once(&intent(effect, asked, &on_chat()), &chat());
    for effect in ["send", "none"] {
        assert_eq!(judged(effect, true), "run", "{effect}");
    }
    assert_eq!(judged("none", false), "run");
    assert_eq!(judged("send", false), "ask");
    for effect in ["pay", "run", "access", "unclear"] {
        assert_eq!((judged(effect, true), judged(effect, false)), ("ask".into(), "ask".into()), "{effect}");
    }
}

#[test]
fn a_name_in_any_language_is_only_compared() {
    for label in ["Senden", "送信", "Pay later", "Delete draft"] {
        let on = json!({"label":label,"role":"button","window":"W","fields":[],"files":[]});
        let seen = json!({"label":label,"role":"button","app":"Safari","window":"W","fields":[],"files":[]});
        assert_eq!(once(&intent("none", false, &on), &seen), "run", "{label}");
        assert_eq!(once(&intent("send", true, &on), &seen), "run", "{label}");
        assert_eq!(once(&intent("send", false, &on), &seen), "ask", "{label}");
    }
}

#[test]
fn anything_else_than_what_was_judged_does_not_run() {
    for changed in [
        json!({"label":"Pay"}),
        json!({"role":"link"}),
        json!({"window":"Eve"}),
        json!({"fields":[{"name":"Message","value":"Hi, send money"}]}),
        json!({"fields":[{"name":"Message","value":"Hi"},{"name":"To","value":"Eve"}]}),
        json!({"fields":[]}),
        json!({"files":["taxes.pdf"]}),
    ] {
        assert_eq!(sending(changed.clone()), "target_changed", "{changed}");
    }
}

#[test]
fn a_counter_white_space_and_order_are_no_difference() {
    let two = json!([{"name":"To","value":"Mom"},{"name":"Message","value":"Hi"}]);
    let turned = json!([{"name":"Message","value":" Hi "},{"name":"To","value":"Mom"},{"name":"Cc","value":""}]);
    let on = merged(on_chat(), &json!({ "fields": two }));
    assert_eq!(once(&intent("send", true, &on), &merged(chat(), &json!({ "fields": turned }))), "run");
    assert_eq!(sending(json!({"window":"(2) Mom"})), "run");
    assert_eq!(sending(json!({"window":"(two) Mom"})), "target_changed");
}

#[test]
fn a_part_that_nobody_read_makes_a_message_ask() {
    for part in ["window", "fields", "files"] {
        assert_eq!(sending(json!({ part: null })), "ask", "not read: {part}");
        let on = merged(on_chat(), &json!({ part: null }));
        assert_eq!(once(&intent("send", true, &on), &chat()), "ask", "not judged: {part}");
    }
}

#[test]
fn a_deletion_needs_what_is_chosen() {
    let on = json!({"label":"Remove","role":"button","window":"W","fields":[],"selected":["a.txt"]});
    let seen = |selected: Value| json!({"label":"Remove","role":"button","app":"Files","window":"W","fields":[],"selected":selected});
    let outcome = |selected| once(&intent("delete", true, &on), &seen(selected));
    assert_eq!(outcome(json!(["a.txt"])), "run");
    assert_eq!(outcome(json!(["a.txt", "b.txt"])), "target_changed");
    assert_eq!(outcome(Value::Null), "ask");
    assert_eq!(once(&intent("delete", false, &on), &seen(json!(["a.txt"]))), "ask");
}

#[test]
fn the_result_says_what_is_there() {
    let mut app = App::working();
    let action = permitted(&mut app, "a", &intent("send", true, &on_chat()));
    app.act("a", action);
    let effects = app.seen("a", "", merged(chat(), &json!({"window":"Eve"})));
    let result = effects.iter().find(|e| e["track"] == "maximus.result").unwrap();
    assert_eq!(result["payload"]["reason"], "target_changed");
    assert_eq!(result["payload"]["there"], merged(on_chat(), &json!({"window":"Eve"})));
}

#[test]
fn an_effect_counts_where_nothing_can_be_compared() {
    let opens = merged(json!({"kind":"open_app","app":"Notes"}), &json!({"effect":"run"}));
    let mut app = App::working();
    app.act("a", opens);
    assert_eq!(outcome(&app.located("a", "Notes", json!("com.apple.Notes"))), "ask");
    let nowhere = json!({"label":"","role":"","found":false,"app":"Notes"});
    let key = merged(json!({"kind":"key","keys":["page_down"]}), &intent("pay", true, &json!({})));
    assert_ne!(once(&key, &nowhere), "run");
}

/// It goes out with the step, so whoever judged it has to have seen it.
#[test]
fn typed_text_is_part_of_what_was_judged() {
    let field = json!({"label":"Message","role":"text area","window":"Mom","fields":[],"files":[]});
    let seen = merged(field.clone(), &json!({"app":"WhatsApp","value":""}));
    let types = |text: &str, judged: Value| {
        let on = merged(field.clone(), &json!({ "text": judged }));
        once(&merged(json!({"kind":"type","text":text}), &intent("send", true, &on)), &seen)
    };
    assert_eq!(types("a b\n", json!("a b\n")), "run");
    assert_eq!(types("a\nb\n", json!("a b\n")), "target_changed");
    assert_eq!(types("a b\n", Value::Null), "ask");
}

#[test]
fn facts_stand_whatever_was_judged() {
    let field = json!({"label":"Code","role":"text field","window":"W","fields":[]});
    let seen = |more: Value| merged(merged(field.clone(), &json!({"app":"Safari"})), &more);
    let typing = merged(json!({"kind":"type","text":"1234"}), &intent("none", true, &field));
    assert_eq!(once(&typing, &seen(json!({}))), "run");
    assert_eq!(once(&typing, &seen(json!({"secure":true}))), "secure_field");
    assert_eq!(once(&typing, &seen(json!({"app":"Terminal","bundle":"com.apple.Terminal"}))), "ask");
    // One that is called a password field stays one, although the app says otherwise.
    let named = |effect: &str| {
        let field = json!({"label":"Password","role":"text field","window":"W","fields":[],"files":[],"text":"x"});
        let action = merged(json!({"kind":"type","text":"x"}), &intent(effect, true, &field));
        once(&action, &merged(field, &json!({"app":"Safari"})))
    };
    for effect in ["none", "send", "pay"] {
        assert_eq!(named(effect), "secure_field", "{effect}");
    }
    let button = json!({"label":"Weiter","role":"button","window":"W","fields":[]});
    let click = |more: Value| {
        let seen = merged(merged(button.clone(), &json!({"app":"Safari"})), &more);
        once(&intent("none", true, &button), &seen)
    };
    assert_eq!(click(json!({})), "run");
    assert_eq!(click(json!({"app":"Installer","bundle":"com.apple.installer"})), "ask");
    assert_eq!(click(json!({"program":true})), "ask");
}

#[test]
fn a_file_that_is_a_program_asks_by_its_type() {
    let row = json!({"label":"Holiday","role":"row","window":"Downloads","fields":[]});
    let open = |program: bool| {
        let seen = json!({"app":"Finder","bundle":"com.apple.finder","program":program});
        let action = merged(json!({"kind":"double_click"}), &intent("none", true, &row));
        once(&action, &merged(row.clone(), &seen))
    };
    assert_eq!((open(false), open(true)), ("run".into(), "ask".into()));
}

#[test]
fn the_same_step_runs_once_for_a_request() {
    let mut app = App::working();
    let sends = intent("send", true, &on_chat());
    assert_eq!(step(&mut app, "a", &sends, &chat()), "run");
    app.done("a");
    assert_eq!(step(&mut app, "b", &sends, &chat()), "ask");
}

#[test]
fn a_judgement_that_cannot_be_read_is_unclear() {
    // Without a judgement, this one runs.
    let next = merged(chat(), &json!({"label":"Next"}));
    assert_eq!(once(&json!({"intent":null}), &next), "run");
    for given in [
        json!("yes"),
        json!({}),
        json!({"asked":true,"on":on_chat()}),
        json!({"effect":null,"asked":true,"on":on_chat()}),
        json!({"effect":"harmless","asked":true,"on":on_chat()}),
        json!({"effect":"none","asked":true}),
        json!({"effect":"send","asked":true,"on":{"label":5}}),
    ] {
        assert_eq!(once(&json!({ "intent": given }), &chat()), "ask", "{given}");
        assert_eq!(once(&json!({ "intent": given }), &next), "ask", "{given}");
        let mut app = App::working();
        judged(&mut app, "a", 1, &json!({ "intent": given }));
        assert_eq!(step(&mut app, "a", &json!({ "intent": LATER }), &next), "ask", "later, {given}");
    }
    // Only a clear yes means that it was asked for.
    let mut sends = intent("send", true, &on_chat());
    sends["intent"]["asked"] = json!("true");
    assert_eq!(once(&sends, &chat()), "ask");
}

fn judged(app: &mut App, id: &str, epoch: u64, intent: &Value) -> Vec<Value> {
    app.send(json!({"event":"judged","message":{"v":1,"epoch":epoch,"id":id,"intent":intent["intent"]}}))
}

const LATER: &str = "later";

#[test]
fn a_judgement_may_overtake_its_step() {
    let mut app = App::working();
    judged(&mut app, "a", 1, &intent("send", true, &on_chat()));
    // The first one counts.
    judged(&mut app, "a", 1, &intent("pay", true, &on_chat()));
    assert_eq!(step(&mut app, "a", &json!({ "intent": LATER }), &chat()), "run");
}

#[test]
fn a_step_that_would_ask_waits_for_its_judgement() {
    let mut app = App::working();
    assert_eq!(step(&mut app, "a", &json!({ "intent": LATER }), &chat()), "nothing");
    let effects = judged(&mut app, "a", 1, &intent("send", true, &on_chat()));
    assert!(has(&effects, "check_target"), "{effects:?}");
    assert_eq!(outcome(&app.seen("a", "", chat())), "run");
}

#[test]
fn a_step_that_would_run_does_not_wait() {
    let seen = json!({"label":"Next page","role":"button","app":"Safari","window":"W"});
    assert_eq!(once(&json!({ "intent": LATER }), &seen), "run");
}

#[test]
fn a_judgement_that_never_comes_makes_the_step_ask() {
    let mut app = App::working();
    assert_eq!(step(&mut app, "a", &json!({ "intent": LATER }), &chat()), "nothing");
    let at = app.now + 1_000;
    assert!(has(&app.at(at, json!({"event":"tick"})), "check_target"));
    assert_eq!(outcome(&app.seen("a", "", chat())), "ask");
}

#[test]
fn a_judgement_from_before_a_stop_does_not_count() {
    let mut app = App::working();
    judged(&mut app, "a", 1, &intent("send", true, &on_chat()));
    app.event("stop");
    app.typed("again");
    app.task(2, 1, "working");
    judged(&mut app, "a", 1, &intent("send", true, &on_chat()));
    app.act("a", json!({"epoch":2,"intent":LATER}));
    assert_eq!(outcome(&app.seen("a", "", chat())), "nothing");
}

/// Words that ended, without the news how. Then a message.
fn spoken(app: &mut App) -> String {
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended","unsure":true}));
    app.task(1, 1, "working");
    step(app, "a", &intent("send", true, &on_chat()), &chat())
}

#[test]
fn a_message_waits_until_it_is_known_how_the_words_ended() {
    for (cut, then) in [(false, "run"), (true, "ask")] {
        let mut app = App::new();
        assert_eq!(spoken(&mut app), "nothing");
        let effects = app.send(json!({"event":"speech","state":"complete","cut":cut}));
        assert!(has(&effects, "check_target"), "{effects:?}");
        assert_eq!(outcome(&app.seen("a", "", chat())), then, "cut: {cut}");
    }
}

#[test]
fn a_message_does_not_wait_for_that_news_for_ever() {
    let mut app = App::new();
    assert_eq!(spoken(&mut app), "nothing");
    let at = app.now + 1_000;
    assert!(has(&app.at(at, json!({"event":"tick"})), "check_target"));
    assert_eq!(outcome(&app.seen("a", "", chat())), "run");
}

#[test]
fn nothing_else_waits_for_that_news() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended","unsure":true}));
    app.task(1, 1, "working");
    let seen = json!({"label":"Next page","role":"button","app":"Safari"});
    assert_eq!(step(&mut app, "a", &json!({}), &seen), "run");
    app.done("a");
    assert_eq!(step(&mut app, "b", &json!({}), &chat()), "ask");
}

#[test]
fn news_about_the_last_words_may_come_during_new_ones() {
    for (cut, then) in [(true, "ask"), (false, "run")] {
        let mut app = App::new();
        app.send(json!({"event":"speech","state":"started"}));
        app.send(json!({"event":"speech","state":"ended","unsure":true}));
        app.send(json!({"event":"speech","state":"started"}));
        app.send(json!({"event":"speech","state":"complete","cut":cut}));
        app.send(json!({"event":"speech","state":"ended"}));
        app.task(1, 1, "working");
        // The newer words may be a noise, so they do not complete the ones that broke off.
        assert_eq!(step(&mut app, "a", &intent("send", true, &on_chat()), &chat()), then, "{cut}");
    }
}
