//! A message that the person asked for goes out without a question, if the real screen shows just that. Everything that is
//! not certain asks.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, find, has, merged, results};
use serde_json::{Value, json};

fn wanted(words: &str) -> App {
    let mut app = App::new();
    app.typed(words);
    app.task(1, 1, "working");
    app
}

fn requested() -> Value {
    json!({"requested":{"to":"Mom","text":"Hi"}})
}

/// The field of the open chat, with the message in it.
fn field() -> Value {
    json!({"label":"Type a message to Mom","role":"text area","app":"Safari","window":"(2) WhatsApp","value":"Hi",
        "context":[{"name":"Text","value":"Mom"}]})
}

fn button() -> Value {
    json!({"label":"Send","role":"button","app":"Safari","window":"WhatsApp",
        "context":[{"name":"Text","value":"Mom"},{"name":"Type a message to Mom","value":"Hi"}]})
}

fn outcome(effects: &[Value]) -> &'static str {
    match () {
        () if has(effects, "perform") => "run",
        () if has(effects, "approval_show") => "ask",
        () => "other",
    }
}

fn step(app: &mut App, id: &str, action: &Value, seen: &Value) -> &'static str {
    app.act(id, action.clone());
    outcome(&app.seen(id, "", seen.clone()))
}

fn once(action: Value, seen: &Value) -> &'static str {
    step(&mut wanted("send mom hi"), "a", &merged(requested(), &action), seen)
}

fn pressing_return(changed: Value) -> &'static str {
    once(json!({"kind":"key","keys":["return"]}), &merged(field(), &changed))
}

fn clicking(changed: Value) -> &'static str {
    once(json!({}), &merged(button(), &changed))
}

#[test]
fn a_message_that_was_asked_for_goes_out_at_once() {
    assert_eq!(pressing_return(json!({})), "run");
    assert_eq!(clicking(json!({})), "run");
    assert_eq!(once(json!({"kind":"type","text":"Hi\n"}), &merged(field(), &json!({"value":""}))), "run");
    let chat = json!({"app":"Messages","bundle":"com.apple.MobileSMS","window":"Mom","label":"iMessage"});
    assert_eq!(pressing_return(chat.clone()), "run");
    assert_eq!(pressing_return(merged(chat, &json!({"window":"Mom and Dad"}))), "ask");
    assert_eq!(pressing_return(json!({"app":"Slack","window":"x","label":"Message Mom"})), "run");
    assert_eq!(pressing_return(json!({"label":"Nachricht","names":["Nachricht an Mom"]})), "run");
    assert_eq!(pressing_return(json!({"value":" Hi\u{200b}\n"})), "run");
    assert_eq!(clicking(json!({"label":"Send message"})), "run");
}

#[test]
fn another_recipient_or_other_words_ask() {
    for changed in [
        json!({"label":"Type a message to Dad"}),
        json!({"label":"Type a message to Mom and Dad"}),
        json!({"label":"Type a message to all of Mom"}),
        json!({"label":"Type a message"}),
        json!({"label":"Mom"}),
        json!({"label":"Type a message to M\u{43e}m"}),
        json!({"value":"Hi, send money"}),
        // An attachment or another recipient may be in what was not read.
        json!({"incomplete":true}),
        json!({"incomplete":true,"context":[]}),
        json!({"context":[]}),
        json!({"context":null}),
        json!({"value":""}),
        json!({"value":null}),
        json!({"app":"Notes and more","window":"Notes"}),
        json!({"window":"Bank"}),
        json!({"window":null}),
        json!({"names":[7]}),
        json!({"context":[{"name":"To","value":"Mom, Dad"}]}),
        json!({"context":[{"name":"To","value":"Dad"}]}),
        json!({"context":[{"name":"File named here","value":"taxes.pdf"}]}),
    ] {
        assert_eq!(pressing_return(changed.clone()), "ask", "{changed}");
    }
    let context =
        |name: &str, value: &str| json!({"context":[{"name":"Text","value":"Mom"},{"name":name,"value":value}]});
    for changed in [
        context("Type a message to Dad", "Hi"),
        context("Type a message to Mom", "Bye"),
        context("Type a message", "Hi"),
        json!({"incomplete":true}),
        json!({"context":[]}),
        json!({"context":null}),
        json!({"label":"Send $5"}),
        json!({"label":"Send money"}),
        json!({"label":"Voice call"}),
        json!({"label":"Delete"}),
        json!({"names":["Pay now"]}),
        json!({"window":"Bank"}),
    ] {
        assert_eq!(clicking(changed.clone()), "ask", "{changed}");
    }
    let lines = json!({"kind":"type","text":"Hi\nHi\n"});
    assert_eq!(once(lines, &merged(field(), &json!({"value":""}))), "ask");
    let more = json!({"kind":"type","text":"Hi\n"});
    assert_eq!(once(more, &merged(field(), &json!({"value":"Never mind. "}))), "ask");
    assert_eq!(once(json!({"kind":"key","keys":["cmd","return"]}), &field()), "ask");
    let paying = json!({"label":"Pay","role":"button","app":"Safari","window":"WhatsApp"});
    assert_eq!(once(json!({}), &paying), "ask");
}

#[test]
fn what_the_server_says_has_to_be_whole() {
    for broken in [
        Value::Null,
        json!(true),
        json!("Mom"),
        json!({}),
        json!({"to":"Mom"}),
        json!({"text":"Hi"}),
        json!({"to":"","text":"Hi"}),
        json!({"to":"…","text":"Hi"}),
        json!({"to":"Mom","text":" "}),
        json!({"to":["Mom"],"text":"Hi"}),
        json!({"to":"Mom","text":"x".repeat(2_001)}),
    ] {
        let action = json!({"kind":"key","keys":["return"],"requested":broken});
        assert_eq!(step(&mut wanted("send mom hi"), "a", &action, &field()), "ask", "{action}");
    }
}

#[test]
fn typed_words_have_to_name_the_recipient() {
    let action = merged(requested(), &json!({"kind":"key","keys":["return"]}));
    // The screen fooled the model: the person asked for something else.
    assert_eq!(step(&mut wanted("read me the news"), "a", &action, &field()), "ask");
    assert_eq!(step(&mut wanted("write hi to my mom"), "a", &action, &field()), "run");
    // It may take more than one sentence.
    let mut app = wanted("send a message to mom");
    app.typed("say hi");
    assert_eq!(step(&mut app, "a", &action, &field()), "run");
    // The core hears no words, so for speech the screen alone has to fit.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(1, 1, "working");
    assert_eq!(step(&mut app, "a", &action, &field()), "run");
}

#[test]
fn it_goes_out_once_for_a_request() {
    let action = merged(requested(), &json!({"kind":"key","keys":["return"]}));
    let mut app = wanted("send mom hi");
    assert_eq!(step(&mut app, "a", &action, &field()), "run");
    app.done("a");
    assert_eq!(step(&mut app, "b", &action, &field()), "ask");
    let mut app = wanted("send mom hi");
    assert_eq!(step(&mut app, "a", &action, &field()), "run");
    app.done("a");
    app.typed("again, hi to mom");
    app.task(1, 1, "working");
    assert_eq!(step(&mut app, "b", &action, &field()), "run");
}

#[test]
fn stop_speech_and_a_no_come_first() {
    let action = merged(requested(), &json!({"kind":"key","keys":["return"]}));
    let mut app = wanted("send mom hi");
    app.act("a", action.clone());
    app.event("stop");
    assert!(!has(&app.seen("a", "", field()), "perform"));

    // It waits while the person speaks, and never goes by half a sentence.
    let mut app = wanted("send mom hi");
    app.act("a", action.clone());
    app.send(json!({"event":"speech","state":"started"}));
    assert!(!has(&app.seen("a", "", field()), "perform"));
    let mut app = wanted("send mom hi");
    app.act("a", merged(action.clone(), &json!({"from_partial":true})));
    assert_eq!(results(&app.seen("a", "", field())), [ended("a", "stale", "unfinished_speech")]);

    let mut app = wanted("send mom hi");
    app.act("a", json!({"kind":"key","keys":["return"]}));
    let card = find(&app.seen("a", "", field()), "approval_show").unwrap().clone();
    app.answer(&card, false);
    app.act("b", action);
    assert_eq!(results(&app.seen("b", "", field())), [ended("b", "denied", "already_denied")]);

    // Something off limits stays so.
    let secret = merged(field(), &json!({"secure":true}));
    assert_eq!(once(json!({"kind":"key","keys":["return"]}), &secret), "other");
}

/// The app can write it to a log, because it says nothing about the screen.
#[test]
fn the_question_says_what_did_not_fit() {
    let action = merged(requested(), &json!({"kind":"key","keys":["return"]}));
    let why = |app: &mut App, action: &Value, changed: Value| {
        app.act("a", action.clone());
        find(&app.seen("a", "", merged(field(), &changed)), "approval_show").unwrap()["not_as_requested"].clone()
    };
    for (changed, expected) in [
        (json!({"window":"Bank"}), "app"),
        (json!({"role":"web area"}), "step"),
        (json!({"incomplete":true}), "not_read"),
        (json!({"context":[{"name":"Attached","value":"a.pdf"}]}), "file"),
        (json!({"value":"Bye"}), "text"),
        (json!({"label":"Type a message"}), "recipient"),
    ] {
        assert_eq!(why(&mut wanted("send mom hi"), &action, changed), expected);
    }
    assert_eq!(why(&mut wanted("read me the news"), &action, json!({})), "request");
    let mut app = wanted("send mom hi");
    assert_eq!(step(&mut app, "first", &action, &field()), "run");
    app.done("first");
    assert_eq!(why(&mut app, &action, json!({})), "again");
    // Nobody said that it was asked for.
    assert_eq!(why(&mut wanted("x"), &json!({"kind":"key","keys":["return"]}), json!({})), Value::Null);
}

/// A long chat is often not read to its end, and that alone is no reason to ask.
#[test]
fn what_is_around_the_field_is_enough() {
    let cut_off = |around: Value| json!({"incomplete":true,"context":[],"around":around});
    let entry = |name: &str, value: &str| json!([{"name":name,"value":value}]);
    // Nothing is there, which is not the same as nothing being known.
    assert_eq!(pressing_return(cut_off(json!([]))), "run");
    assert_eq!(pressing_return(json!({"incomplete":true,"context":[]})), "ask");
    assert_eq!(pressing_return(cut_off(entry("Buttons and areas", "Attach\nEmoji"))), "run");
    assert_eq!(clicking(cut_off(entry("Type a message to Mom", "Hi"))), "run");
    // A file that was sent long ago stays where it is.
    let history = json!([{"name":"File named here","value":"old.pdf"}]);
    assert_eq!(pressing_return(json!({"context":history,"around":[]})), "run");
    assert_eq!(pressing_return(json!({"context":history})), "ask");

    for around in [
        entry("File named here", "taxes.pdf"),
        entry("To", "Mom, Dad"),
        Value::Null,
        json!("nothing"),
        json!([{"name":"Text"}]),
        entry("Text", &"x".repeat(200_001)),
    ] {
        assert_eq!(pressing_return(cut_off(around.clone())), "ask", "{:.80}", around.to_string());
    }
    // The recipient and the words still have to fit.
    assert_eq!(pressing_return(merged(cut_off(json!([])), &json!({"label":"Type a message to Dad"}))), "ask");
    assert_eq!(pressing_return(merged(cut_off(json!([])), &json!({"value":null}))), "ask");
    assert_eq!(clicking(cut_off(json!([]))), "ask");
}

/// Its file may be shown in a preview that is not around the field.
#[test]
fn a_caption_asks() {
    let app = json!({"app":"WhatsApp","bundle":"net.whatsapp.WhatsApp","window":"Mom","around":[]});
    let named = |label: &str, more: Value| merged(merged(app.clone(), &json!({"label":label})), &more);
    assert_eq!(pressing_return(named("Type a message", json!({}))), "run");
    assert_eq!(pressing_return(named("Add a caption", json!({}))), "ask");
    assert_eq!(pressing_return(named("Add a caption", json!({"names":["Type a message to Mom"]}))), "ask");
    assert_eq!(pressing_return(named("Add a caption", json!({"context":[{"name":"To","value":"Mom"}]}))), "ask");
    assert_eq!(pressing_return(named("", json!({}))), "ask");
    let click =
        |field: &str| clicking(merged(app.clone(), &json!({"context":[],"around":[{"name":field,"value":"Hi"}]})));
    assert_eq!(click("Type a message"), "run");
    assert_eq!(click("Add a caption"), "ask");
}

#[test]
fn a_message_asks_after_words_that_broke_off() {
    let press = json!({"kind":"key","keys":["return"]});
    let speak = |app: &mut App, end: Value| {
        app.send(json!({"event":"speech","state":"started"}));
        app.send(merged(json!({"event":"speech","state":"ended"}), &end));
    };
    for (end, expected) in [
        (json!({}), "run"),
        (json!({"cut":false}), "run"),
        (json!({"cut":null}), "run"),
        (json!({"cut":true}), "ask"),
        (json!({"cut":"yes"}), "ask"),
    ] {
        let mut app = wanted("send mom hi");
        speak(&mut app, end.clone());
        // The server says that the newer words were not for it. Without that, the step waits for them.
        app.send(json!({"event":"task","message":{"v":1,"epoch":1,"task":"t2","rev":1,"ask":2,"state":"ignored"}}));
        let step = merged(merged(requested(), &press), &json!({"ask":1}));
        app.act("a", step.clone());
        let effects = app.seen("a", "", field());
        assert_eq!(outcome(&effects), expected, "{end}");
        if expected == "ask" {
            let card = find(&effects, "approval_show").unwrap().clone();
            assert_eq!(card["not_as_requested"], "unfinished");
            app.answer(&card, true);
            assert_eq!(outcome(&app.seen("a", "", field())), "run");
        }
    }
    // A step that waits for the end of the words is held as well.
    let mut app = wanted("send mom hi");
    app.act("a", merged(requested(), &press));
    app.send(json!({"event":"speech","state":"started"}));
    assert_eq!(outcome(&app.seen("a", "", field())), "other");
    app.send(json!({"event":"speech","state":"ended","cut":true}));
    app.at(app.now + common::VOICE_HOLD_MS, json!({"event":"tick"}));
    assert_eq!(outcome(&app.seen("a", "", field())), "ask");
    // What the person asks for afterwards is a request of its own.
    let mut app = wanted("send mom hi");
    speak(&mut app, json!({"cut":true}));
    app.typed("send mom hi");
    let newest = app.ask;
    app.task(1, 1, "working");
    app.act("a", merged(merged(requested(), &press), &json!({"ask":newest})));
    assert_eq!(outcome(&app.seen("a", "", field())), "run");
}

fn speaks(app: &mut App) {
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(1, 1, "working");
}

fn press() -> Value {
    merged(requested(), &json!({"kind":"key","keys":["return"]}))
}

/// The person said no to this message on a card.
fn refused(action: Value, seen: &Value) -> App {
    let mut app = wanted("send mom hi");
    app.act("no", action);
    let card = find(&app.seen("no", "", seen.clone()), "approval_show").unwrap().clone();
    app.answer(&card, false);
    app
}

#[test]
fn a_no_to_a_message_stays_until_it_is_asked_for_again() {
    let plain = json!({"kind":"key","keys":["return"]});
    // Any other words, and however the step is made this time.
    let mut app = refused(plain.clone(), &field());
    speaks(&mut app);
    assert_eq!(step(&mut app, "a", &press(), &field()), "ask");
    let mut app = refused(plain.clone(), &field());
    speaks(&mut app);
    assert_eq!(step(&mut app, "a", &requested(), &button()), "ask");
    let mut app = refused(json!({}), &button());
    speaks(&mut app);
    assert_eq!(step(&mut app, "a", &press(), &field()), "ask");
    let empty = merged(field(), &json!({"value":""}));
    let mut app = refused(json!({"kind":"type","text":"Hi\n"}), &empty);
    app.event("resume");
    app.task(1, 1, "working");
    assert_eq!(step(&mut app, "a", &press(), &field()), "ask");
    for (words, then) in [("thanks", "ask"), ("not to mom", "ask"), ("send mom hi", "run"), ("say Hi! to Mom", "run")] {
        let mut app = refused(plain.clone(), &field());
        app.typed(words);
        app.task(1, 1, "working");
        assert_eq!(step(&mut app, "a", &press(), &field()), then, "{words}");
    }
    // Neither Stop nor forgetting undoes it.
    let mut app = refused(plain, &field());
    app.event("clear_memory");
    app.event("stop");
    app.typed("mom?");
    app.task(2, 1, "working");
    assert_eq!(step(&mut app, "a", &merged(press(), &json!({"epoch":2})), &field()), "ask");
}

#[test]
fn a_message_goes_out_twice_only_if_it_is_asked_for_twice() {
    // Without a question the first time.
    let mut app = wanted("send mom hi");
    assert_eq!(step(&mut app, "a", &press(), &field()), "run");
    app.done("a");
    speaks(&mut app);
    assert_eq!(step(&mut app, "b", &press(), &field()), "ask");
    // With a card the first time.
    let mut app = wanted("send mom hi");
    app.act("a", json!({"kind":"key","keys":["return"]}));
    let card = find(&app.seen("a", "", field()), "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert_eq!(outcome(&app.seen("a", "", field())), "run");
    app.done("a");
    assert_eq!(step(&mut app, "b", &press(), &field()), "ask");
    // Another message is none of these.
    let mut app = wanted("send mom hi and dad hi");
    assert_eq!(step(&mut app, "a", &press(), &field()), "run");
    app.done("a");
    let to_dad = merged(press(), &json!({"requested":{"to":"Dad","text":"Hi"}}));
    assert_eq!(step(&mut app, "b", &to_dad, &merged(field(), &json!({"label":"Type a message to Dad"}))), "run");
}

#[test]
fn an_app_that_cannot_protect_a_message_gets_a_question() {
    let all = ["cut", "front", "around"];
    let with = |tells: Value| {
        let mut app = App::new();
        app.core = maximus_core::Core::new(&json!({ "tells": tells }).to_string());
        app.typed("send mom hi");
        app.task(1, 1, "working");
        step(&mut app, "a", &press(), &field())
    };
    assert_eq!(with(json!(all)), "run");
    assert_eq!(with(json!(["more", "around", "front", "cut"])), "run");
    for left_out in all {
        let rest: Vec<&str> = all.into_iter().filter(|name| *name != left_out).collect();
        assert_eq!(with(json!(rest)), "ask", "{left_out}");
    }
    for tells in [Value::Null, json!(true), json!("cut front around"), json!([])] {
        assert_eq!(with(tells.clone()), "ask", "{tells}");
    }
    // Only at the start: nothing that happens later adds one.
    let mut app = App::new();
    app.core = maximus_core::Core::new("{}");
    app.send(json!({"event":"settings","settings":{"tells":all}}));
    app.typed("send mom hi");
    app.task(1, 1, "working");
    app.act("a", press());
    let card = find(&app.seen("a", "", field()), "approval_show").unwrap().clone();
    assert_eq!(card["not_as_requested"], "abilities");
}

#[test]
fn a_noise_does_not_complete_words_that_broke_off() {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended","cut":true}));
    let broken = app.ask;
    speaks(&mut app);
    assert!(app.ask > broken);
    assert_eq!(step(&mut app, "a", &press(), &field()), "ask");
    // Once the server is done with the broken words, new ones are a request of their own.
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended","cut":true}));
    app.task(1, 1, "done");
    speaks(&mut app);
    assert_eq!(step(&mut app, "a", &press(), &field()), "run");
}
