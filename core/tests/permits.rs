//! What the server took from the person's words lets one step run, if the real screen has just that name and that text.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged, results};
use serde_json::{Value, json};

/// Words were spoken, so the core does not know them.
fn spoken() -> App {
    let mut app = App::new();
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(1, 1, "working");
    app
}

fn permit(app: &mut App, id: &str, extra: Value) -> Vec<Value> {
    let base = json!({"v":1,"epoch":1,"ask":app.ask,"from":app.ask,"id":id,"effect":"send","to":"Mom","text":"Hi"});
    app.send(json!({"event":"permit","message":merged(base, &extra)}))
}

fn sends() -> Value {
    json!({"kind":"key","keys":["return"],"effect":"send","permit":"p1"})
}

/// The message field of the open chat, with the message in it.
fn chat() -> Value {
    json!({"label":"Nachricht","role":"text area","app":"WhatsApp","window":"Mom","value":"Hi",
        "fields":[{"name":"Nachricht","value":"Hi"}],"files":[]})
}

fn outcome(effects: &[Value]) -> String {
    match () {
        () if has(effects, "perform") => "run".to_owned(),
        () if has(effects, "approval_show") => "ask".to_owned(),
        () => results(effects).first().map_or("nothing".to_owned(), |(_, _, reason)| reason.clone()),
    }
}

/// A step with the permit "" gets an open one of its own, whose name is nowhere on the screen.
fn step(app: &mut App, id: &str, action: Value, seen: Value) -> String {
    let own = format!("for {id}");
    let action = if action["permit"] == "" {
        let epoch = action["epoch"].as_u64().unwrap_or(1);
        permit(app, &own, json!({"epoch":epoch,"to":format!("Somebody {id}"),"text":null}));
        merged(action, &json!({ "permit": own }))
    } else {
        action
    };
    app.act(id, action);
    outcome(&app.seen(id, "", seen))
}

fn once(given: Value, action: Value, changed: Value) -> String {
    let mut app = spoken();
    permit(&mut app, "p1", given);
    step(&mut app, "a", merged(sends(), &action), merged(chat(), &changed))
}

#[test]
fn a_message_that_a_permit_names_goes_out_at_once() {
    assert_eq!(once(json!({}), json!({}), json!({})), "run");
    assert_eq!(once(json!({}), json!({}), json!({"window":"(3) Mom"})), "run");
    assert_eq!(once(json!({}), json!({}), json!({"window":"Chat","names":["Mom"]})), "run");
    let typed = |text: &str, held: Value| {
        once(json!({}), json!({"kind":"type","text":text}), json!({"value":"","fields":held}))
    };
    assert_eq!(typed("Hi\n", json!([])), "run");
    assert_eq!(typed("Hi\n", json!([{"name":"Betreff","value":"Oh"}])), "ask");
    assert_eq!(typed("Hi\nHi\n", json!([])), "ask");
    // It carries something that nobody can see.
    assert_eq!(typed("Hi\u{e0073}\u{e0065}\u{e0063}\u{e0072}\u{e0065}\u{e0074}\n", json!([])), "ask");
}

#[test]
fn anything_else_asks() {
    for changed in [
        json!({"window":"Mom and Dad"}),
        json!({"window":"mom"}),
        json!({"window":"Eve"}),
        json!({"window":null}),
        json!({"fields":[{"name":"Nachricht","value":"Hi there"}]}),
        json!({"fields":[{"name":"Nachricht","value":"Hi"},{"name":"Cc","value":"Eve"}]}),
        json!({"fields":null}),
        json!({"value":"Hi there"}),
        json!({"value":null}),
        json!({"window":"Mom ❤"}),
        json!({"role":"web area"}),
        json!({"files":["taxes.pdf"]}),
        json!({"files":null}),
    ] {
        assert_eq!(once(json!({}), json!({}), changed.clone()), "ask", "{changed}");
    }
    // A message that has the name in it does not say whom it goes to.
    let named = json!({"window":"Eve","value":"Mom","fields":[{"name":"Nachricht","value":"Mom"}]});
    assert_eq!(once(json!({"text":"Mom"}), json!({}), named), "ask");
}

#[test]
fn a_permit_without_text_or_for_something_else_is_not_enough() {
    assert_eq!(once(json!({"text":null}), json!({}), json!({})), "ask");
    assert_eq!(once(json!({"text":5}), json!({}), json!({})), "ask");
    assert_eq!(once(json!({"effect":"pay"}), json!({}), json!({})), "ask");
    for effect in ["pay", "run", "access", "unclear", "delete", "something"] {
        assert_eq!(once(json!({}), json!({ "effect": effect }), json!({})), "ask", "{effect}");
    }
    assert_eq!(once(json!({}), json!({"permit":"p2"}), json!({})), "ask");
    assert_eq!(once(json!({}), json!({"permit":null}), json!({})), "ask");
}

#[test]
fn an_effect_alone_only_makes_a_step_stricter() {
    let plain = json!({"label":"Next page","role":"button"});
    let click = |effect: &str| json!({"kind":"click","effect":effect,"permit":null});
    assert_eq!(once(json!({}), click("none"), plain.clone()), "run");
    assert_eq!(once(json!({}), click("send"), plain), "ask");
    // The name says that it sends, so the label does not count.
    assert_eq!(once(json!({}), click("none"), json!({"label":"Send","role":"button"})), "ask");
}

#[test]
fn a_permit_never_opens_what_is_off_limits() {
    let secret = json!({"role":"text field","secure":true,"fields":[]});
    assert_eq!(once(json!({}), json!({"kind":"type","text":"Hi"}), secret.clone()), "secure_field");
    let named = json!({"label":"Password","role":"text field","value":"","fields":[]});
    assert_eq!(once(json!({}), json!({"kind":"type","text":"Hi\n"}), named), "secure_field");
}

#[test]
fn a_deletion_needs_exactly_what_is_chosen() {
    let deletes = |action: Value, selected: Value| {
        let row = json!({"label":"Old list","role":"row","app":"Files","window":"Files","value":null,"fields":[],"selected":selected});
        once(json!({"effect":"delete","what":"Old list"}), merged(json!({"effect":"delete"}), &action), row)
    };
    let key = |keys: Value| json!({ "keys": keys });
    assert_eq!(deletes(key(json!(["cmd", "delete"])), json!(["Old list"])), "run");
    assert_eq!(deletes(key(json!(["delete"])), json!(["Old list"])), "run");
    for selected in [json!(["Old list", "New list"]), json!(["New list"]), json!([]), Value::Null] {
        assert_eq!(deletes(key(json!(["cmd", "delete"])), selected.clone()), "ask", "{selected}");
    }
    // This one empties the bin.
    assert_eq!(deletes(key(json!(["cmd", "shift", "delete"])), json!(["Old list"])), "ask");
}

/// Only its name says what a button does, and a permit does not know that.
#[test]
fn a_button_is_never_covered() {
    let click = json!({"kind":"click"});
    for label in ["Senden", "Pay", "Delete chat"] {
        assert_eq!(once(json!({}), click.clone(), json!({"label":label,"role":"button"})), "ask", "{label}");
    }
    let trash = json!({"label":"Empty Trash","role":"button","selected":["Old list"]});
    let deletes = merged(click, &json!({"effect":"delete"}));
    assert_eq!(once(json!({"effect":"delete","what":"Old list"}), deletes, trash), "ask");
}

#[test]
fn a_permit_is_used_up_by_its_step() {
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    assert_eq!(step(&mut app, "a", sends(), chat()), "run");
    app.done("a");
    // The same name does not come back either.
    permit(&mut app, "p1", json!({"text":"Bye"}));
    let bye = merged(chat(), &json!({"value":"Bye","fields":[{"name":"Nachricht","value":"Bye"}]}));
    assert_eq!(step(&mut app, "b", sends(), bye.clone()), "ask");
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    permit(&mut app, "p2", json!({"text":"Bye"}));
    assert_eq!(step(&mut app, "a", sends(), chat()), "run");
    app.done("a");
    assert_eq!(step(&mut app, "b", merged(sends(), &json!({"permit":"p2"})), bye), "run");
}

#[test]
fn the_server_takes_a_permit_back() {
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    permit(&mut app, "p1", json!({"withdrawn":true}));
    permit(&mut app, "p1", json!({}));
    assert_eq!(step(&mut app, "a", sends(), chat()), "ask");
}

#[test]
fn new_words_take_every_permit_back_at_once() {
    for (event, ended) in [
        (json!({"event":"speech","state":"started"}), Some(json!({"event":"speech","state":"ended"}))),
        (json!({"event":"typed","text":"wait, not mom"}), None),
    ] {
        let mut app = spoken();
        let old = app.ask;
        permit(&mut app, "p1", json!({}));
        app.send(event.clone());
        ended.into_iter().for_each(|ended| drop(app.send(ended)));
        // One that was on its way belongs to the earlier words.
        permit(&mut app, "p1", json!({ "ask": old }));
        app.task(1, 1, "working");
        assert_eq!(step(&mut app, "a", sends(), chat()), "ask", "{event}");
    }
}

#[test]
fn typed_words_must_have_the_name_in_them() {
    for (words, then) in [("tell mom hi", "run"), ("tell eve hi", "ask")] {
        let mut app = App::new();
        app.typed(words);
        app.task(1, 1, "working");
        permit(&mut app, "p1", json!({}));
        assert_eq!(step(&mut app, "a", sends(), chat()), then, "{words}");
    }
}

#[test]
fn a_permit_that_does_not_fit_waits_for_the_judgement() {
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    let elsewhere = merged(chat(), &json!({"window":"WhatsApp"}));
    assert_eq!(step(&mut app, "a", merged(sends(), &json!({"intent":"later"})), elsewhere.clone()), "nothing");
    let on = json!({"label":"Nachricht","role":"text area","window":"WhatsApp","files":[],
        "fields":[{"name":"Nachricht","value":"Hi"}]});
    let intent = json!({"effect":"send","asked":true,"on":on});
    let effects = app.send(json!({"event":"judged","message":{"v":1,"epoch":1,"id":"a","intent":intent}}));
    assert!(has(&effects, "check_target"), "{effects:?}");
    assert_eq!(outcome(&app.seen("a", "", elsewhere)), "run");
}

/// The server alone cannot say that something was asked for.
#[test]
fn a_judgement_needs_an_open_permit_for_the_same_effect() {
    let button = json!({"label":"Senden","role":"button","value":null,"window":"Anna"});
    let on = json!({"label":"Senden","role":"button","window":"Anna","files":[],"fields":[{"name":"Nachricht","value":"Hi"}]});
    let judged = json!({"kind":"click","effect":null,"intent":{"effect":"send","asked":true,"on":on}});
    // The names differ, so only the judgement can say that this is the one.
    let sister = json!({"to":"my sister","text":null});
    assert_eq!(once(sister.clone(), judged.clone(), button.clone()), "run");
    for (given, action) in [
        (json!({"effect":"delete","what":"my sister"}), json!({})),
        (json!({"effect":"pay"}), json!({})),
        (json!({"id":"p2"}), json!({})),
        (sister.clone(), json!({"permit":null})),
        (sister.clone(), json!({"permit":"p2"})),
    ] {
        assert_eq!(once(given.clone(), merged(judged.clone(), &action), button.clone()), "ask", "{given} {action}");
    }
    // One is good for one step.
    let mut app = spoken();
    permit(&mut app, "p1", sister);
    let (first, seen) = (merged(sends(), &judged), merged(chat(), &button));
    assert_eq!(step(&mut app, "a", first.clone(), seen.clone()), "run");
    app.done("a");
    let elsewhere = json!({"window":"Eve"});
    let second = merged(first, &json!({"intent":{"effect":"send","asked":true,"on":merged(on, &elsewhere)}}));
    assert_eq!(step(&mut app, "b", second, merged(seen, &elsewhere)), "ask");
}

/// Asks for a step until the person answers it, and returns the app after that.
fn answered(yes: bool) -> App {
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    app.act("first", sends());
    let elsewhere = merged(chat(), &json!({"window":"WhatsApp"}));
    let card = common::find(&app.seen("first", "", elsewhere.clone()), "approval_show").unwrap().clone();
    app.answer(&card, yes);
    if yes {
        assert_eq!(outcome(&app.seen("first", "", elsewhere)), "run");
        app.done("first");
    }
    app
}

fn speaks(app: &mut App) {
    app.send(json!({"event":"speech","state":"started"}));
    app.send(json!({"event":"speech","state":"ended"}));
    app.task(1, 1, "working");
}

#[test]
fn an_answer_uses_up_the_permit() {
    for yes in [true, false] {
        assert_eq!(step(&mut answered(yes), "a", sends(), chat()), "ask", "{yes}");
    }
}

#[test]
fn what_went_out_or_was_answered_needs_newer_words() {
    let sent = || {
        let mut app = spoken();
        permit(&mut app, "p1", json!({}));
        assert_eq!(step(&mut app, "first", sends(), chat()), "run");
        app.done("first");
        app
    };
    for (name, before) in
        [("sent", &sent as &dyn Fn() -> App), ("yes", &|| answered(true)), ("no", &|| answered(false))]
    {
        // The server repeats what still holds, but the words are the old ones, or it does not say.
        for from in [json!(1), Value::Null, json!(99)] {
            let mut app = before();
            speaks(&mut app);
            permit(&mut app, "p2", json!({ "from": from }));
            assert_eq!(step(&mut app, "a", merged(sends(), &json!({"permit":"p2"})), chat()), "ask", "{name} {from}");
        }
        let mut app = before();
        speaks(&mut app);
        permit(&mut app, "p2", json!({}));
        assert_eq!(step(&mut app, "a", merged(sends(), &json!({"permit":"p2"})), chat()), "run", "{name}");
    }
}

/// A permit and a judgement for the same message are one message.
#[test]
fn a_judgement_does_not_send_it_again() {
    let on = json!({"label":"Senden","role":"button","window":"Mom","files":[],"fields":[{"name":"Nachricht","value":"Hi"}]});
    let judged = json!({"permit":"p2","intent":{"effect":"send","asked":true,"on":on}});
    let button = merged(chat(), &json!({"label":"Senden","role":"button","value":null}));
    for permit_first in [true, false] {
        let mut app = spoken();
        permit(&mut app, "p1", json!({}));
        permit(&mut app, "p2", json!({}));
        let steps = [(sends(), chat()), (judged.clone(), button.clone())];
        let (first, second) = if permit_first { (&steps[0], &steps[1]) } else { (&steps[1], &steps[0]) };
        assert_eq!(step(&mut app, "a", first.0.clone(), first.1.clone()), "run");
        app.done("a");
        assert_eq!(step(&mut app, "b", second.0.clone(), second.1.clone()), "ask", "{permit_first}");
    }
}

#[test]
fn words_that_broke_off_give_no_permission() {
    let broken = || {
        let mut app = App::new();
        app.send(json!({"event":"speech","state":"started"}));
        app.send(json!({"event":"speech","state":"ended","cut":true}));
        app.task(1, 1, "working");
        app
    };
    let mut app = broken();
    permit(&mut app, "p1", json!({}));
    assert_eq!(step(&mut app, "a", sends(), chat()), "ask");
    for (from, then) in [(1, "ask"), (2, "run")] {
        let mut app = broken();
        speaks(&mut app);
        permit(&mut app, "p1", json!({ "from": from }));
        assert_eq!(step(&mut app, "a", sends(), chat()), then, "{from}");
    }
}

#[test]
fn a_lost_connection_takes_permits_back() {
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    app.send(json!({"event":"connection","up":false}));
    app.send(json!({"event":"connection","up":true}));
    app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":true}}));
    app.send(json!({"event":"frame","frame":2,"display":1}));
    app.act("a", merged(sends(), &json!({"frame":2})));
    assert_ne!(outcome(&app.seen("a", "", chat())), "run");
}

#[test]
fn a_permit_that_fits_does_not_wait_for_a_judgement() {
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    assert_eq!(step(&mut app, "a", merged(sends(), &json!({"intent":"later"})), chat()), "run");
}

#[test]
fn an_app_that_cannot_protect_it_gets_a_question() {
    let all = ["cut", "front", "fields", "files"];
    let with = |settings: Value| {
        let mut app = App::new();
        app.core = maximus_core::Core::new(&settings.to_string());
        app.typed("send mom hi");
        app.task(1, 1, "working");
        permit(&mut app, "p1", json!({}));
        app.act("a", sends());
        app.seen("a", "", chat())
    };
    assert_eq!(outcome(&with(json!({ "tells": all }))), "run");
    for left_out in all {
        let rest: Vec<&str> = all.into_iter().filter(|name| *name != left_out).collect();
        let effects = with(json!({ "tells": rest }));
        assert_eq!(common::find(&effects, "approval_show").unwrap()["not_as_requested"], "abilities", "{left_out}");
    }
}

/// The same step with the server's judgement in place of the permit. The permit is only named.
fn judged(permit: &str, extra: Value) -> Value {
    let on = json!({"label":"Nachricht","role":"text area","window":"Mom","files":[],
        "fields":[{"name":"Nachricht","value":"Hi"}]});
    let intent = json!({"effect":"send","asked":true,"on":merged(on, &extra)});
    json!({"kind":"key","keys":["return"],"effect":"send","permit":permit,"intent":intent})
}

/// "Tell Mom hi", which went out, and then something about somebody else.
#[test]
fn a_permit_for_something_else_shows_no_new_words() {
    for other in [json!({"to":"Dad","text":"Bye"}), json!({"effect":"delete","what":"Old list"})] {
        let mut app = spoken();
        permit(&mut app, "p1", json!({}));
        assert_eq!(step(&mut app, "first", sends(), chat()), "run");
        app.done("first");
        speaks(&mut app);
        permit(&mut app, "p2", other.clone());
        assert_eq!(step(&mut app, "a", judged("p2", json!({})), chat()), "ask", "{other}");

        let mut app = App::new();
        app.send(json!({"event":"speech","state":"started"}));
        app.send(json!({"event":"speech","state":"ended","cut":true}));
        speaks(&mut app);
        permit(&mut app, "p2", other.clone());
        assert_eq!(step(&mut app, "a", judged("p2", json!({})), chat()), "ask", "cut, {other}");
    }
}

/// A core that shows a card for this message.
fn shows_a_card(seen: Value) -> (App, Value) {
    let mut app = spoken();
    app.act("card", json!({"kind":"key","keys":["return"],"effect":"send"}));
    let card = common::find(&app.seen("card", "", seen), "approval_show").unwrap().clone();
    (app, card)
}

/// They said yes, but the step did not run, because they went on speaking or the screen changed.
#[test]
fn a_yes_counts_as_an_answer_also_if_nothing_ran() {
    let (mut app, card) = shows_a_card(chat());
    app.answer(&card, true);
    app.task(1, 2, "working");
    let again = merged(judged("", json!({})), &json!({"rev":2}));
    assert_eq!(step(&mut app, "a", again, chat()), "ask");
}

/// Something in another field does not make it another message.
#[test]
fn one_more_field_does_not_send_it_again() {
    let mut app = spoken();
    assert_eq!(step(&mut app, "first", judged("", json!({})), chat()), "run");
    app.done("first");
    let fields = json!({"fields":[{"name":"Nachricht","value":"Hi"},{"name":"Suchen","value":"Mo"}]});
    let more = judged("", fields.clone());
    assert_eq!(step(&mut app, "a", more, merged(chat(), &fields)), "ask");
}

/// Every line is a message of its own, and only one was judged.
#[test]
fn several_messages_at_once_ask() {
    let types = |text: &str| {
        let empty = json!({"value":"","fields":[]});
        let action = merged(judged("", json!({"fields":[],"text":text})), &json!({"kind":"type","text":text}));
        step(&mut spoken(), "a", action, merged(chat(), &empty))
    };
    assert_eq!(types("Hi\n"), "run");
    assert_eq!(types("Hi\nMom\n"), "ask");
    assert_eq!(types("Hi\nMom"), "ask");
}

/// The words in "don't send mom hi" are those of the message.
#[test]
fn typed_words_alone_do_not_free_a_message() {
    let mut app = App::new();
    app.typed("send mom hi");
    app.task(1, 1, "working");
    app.act("card", json!({"kind":"key","keys":["return"],"effect":"send"}));
    let card = common::find(&app.seen("card", "", chat()), "approval_show").unwrap().clone();
    app.answer(&card, false);
    app.typed("don't send mom hi");
    app.task(1, 1, "working");
    permit(&mut app, "p2", json!({"text":null}));
    assert_eq!(step(&mut app, "a", judged("p2", json!({})), chat()), "ask");
}

/// How a card goes away without an answer, and the number of the request and version after that.
fn withdrawn(app: &mut App, how: &str) -> Value {
    match how {
        "stop" => {
            app.event("stop");
            app.typed("please tell somebody a");
            app.send(json!({"event":"task","message":
                {"v":1,"epoch":2,"task":"u","rev":1,"ask":app.ask,"state":"working","title":"Chart"}}));
            json!({"epoch":2,"task":"u"})
        }
        _ => {
            speaks(app);
            app.task(1, 2, "working");
            json!({"rev":2})
        }
    }
}

#[test]
fn a_card_that_was_taken_away_counts_as_a_no() {
    for how in ["stop", "correction"] {
        let (mut app, _) = shows_a_card(chat());
        let now = withdrawn(&mut app, how);
        assert_eq!(step(&mut app, "a", merged(judged("", json!({})), &now), chat()), "ask", "{how}");
    }
}

/// They wrote "no", and the second Return came as a yes to the card that had just gone away.
#[test]
fn a_late_yes_to_a_card_that_went_away_is_no_yes() {
    let (mut app, card) = shows_a_card(chat());
    app.typed("no");
    app.answer(&card, true);
    let now = withdrawn(&mut app, "correction");
    let hello = json!({"value":"Hello","fields":[{"name":"Nachricht","value":"Hello"}]});
    let action = merged(judged("", json!({"fields":[{"name":"Nachricht","value":"Hello"}]})), &now);
    assert_eq!(step(&mut app, "a", action, merged(chat(), &hello)), "ask");
}

/// Another text is no way round a no, and neither is another name of the same chat.
#[test]
fn a_no_holds_for_the_recipient() {
    let refused = |more: Value| {
        let (mut app, card) = shows_a_card(merged(chat(), &more));
        app.answer(&card, false);
        app
    };
    let other = json!({"fields":[{"name":"Nachricht","value":"Hello"}]});
    let hello = merged(merged(chat(), &json!({"value":"Hello"})), &other);
    assert_eq!(step(&mut refused(json!({})), "a", judged("", other.clone()), hello.clone()), "ask");
    let elsewhere = merged(hello.clone(), &json!({"window":"Dad"}));
    let to_dad = judged("", merged(other.clone(), &json!({"window":"Dad"})));
    assert_eq!(step(&mut refused(json!({})), "a", to_dad, elsewhere), "run");
    // The window was called "WhatsApp" then, and only the field said whom it goes to.
    let by_field = json!({"window":"WhatsApp","names":["Mom"]});
    assert_eq!(step(&mut refused(by_field), "a", judged("", other.clone()), hello.clone()), "ask");
    // Newer words ask for it.
    let mut app = refused(json!({}));
    speaks(&mut app);
    permit(&mut app, "p2", json!({"text":"Hello"}));
    assert_eq!(step(&mut app, "a", merged(sends(), &json!({"permit":"p2"})), hello), "run");
}

#[test]
fn another_name_of_the_chat_does_not_send_it_again() {
    let mut app = spoken();
    permit(&mut app, "p1", json!({}));
    let by_field = merged(chat(), &json!({"window":"WhatsApp","names":["Mom"]}));
    assert_eq!(step(&mut app, "first", sends(), by_field), "run");
    app.done("first");
    assert_eq!(step(&mut app, "a", judged("", json!({})), chat()), "ask");
}

/// A new core on a connection that the server goes on with: it cannot know what went out before.
#[test]
fn nothing_from_before_a_restart_goes_out_by_itself() {
    for (resumed, then) in [(true, "ask"), (false, "run")] {
        for with_a_permit in [true, false] {
            let mut app = App::new();
            app.send(json!({"event":"connection","up":true}));
            app.send(json!({"event":"ready","message":{"v":1,"epoch":1,"resumed":resumed}}));
            app.typed("send mom hi");
            app.task(1, 1, "working");
            // Without its text, it does not fit by itself.
            permit(&mut app, "p1", if with_a_permit { json!({}) } else { json!({"text":null}) });
            app.send(json!({"event":"frame","frame":1,"display":1}));
            let action = if with_a_permit { sends() } else { judged("p1", json!({})) };
            assert_eq!(step(&mut app, "a", action, chat()), then, "{resumed} {with_a_permit}");
        }
    }
}

/// Whoever gives the computer back says no words, so nothing new was asked for.
#[test]
fn giving_the_computer_back_asks_for_nothing() {
    let mut app = App::new();
    app.typed("send mom hi");
    app.task(1, 1, "working");
    permit(&mut app, "p1", json!({}));
    assert_eq!(step(&mut app, "first", sends(), chat()), "run");
    app.done("first");
    app.event("resume");
    app.task(1, 1, "working");
    permit(&mut app, "p2", json!({}));
    assert_eq!(step(&mut app, "a", merged(sends(), &json!({"permit":"p2"})), chat()), "ask");
}

/// "No, say hello instead" takes the card away and asks for the other message.
#[test]
fn a_correction_goes_out_although_it_took_a_card_away() {
    let (mut app, _) = shows_a_card(chat());
    let now = withdrawn(&mut app, "correction");
    permit(&mut app, "p2", json!({"text":"Hello"}));
    let hello = json!({"value":"Hello","fields":[{"name":"Nachricht","value":"Hello"}]});
    let action = merged(merged(sends(), &json!({"permit":"p2"})), &now);
    assert_eq!(step(&mut app, "a", action, merged(chat(), &hello)), "run");
}

/// The app saw a change while the card was there, so the core looks once more.
fn looks_again(app: &mut App, seen: &Value) -> Vec<Value> {
    let effects = app.seen("card", "", seen.clone());
    assert!(has(&effects, "approval_hide") && has(&effects, "check_target"), "{effects:?}");
    app.seen("card", "", seen.clone())
}

/// The app looks at a card's control again and again, and the screen can change before anybody answers.
#[test]
fn a_card_that_went_away_by_itself_counts_as_a_no() {
    for (changed, reason) in [(json!({"label":"Other"}), "target_changed"), (json!({"secure":true}), "secure_field")] {
        let mut app = spoken();
        // It asks because the field still holds something else.
        let empty = json!({"files":null});
        permit(&mut app, "p1", json!({"text":null}));
        app.act("card", judged("p1", json!({})));
        assert_eq!(outcome(&app.seen("card", "", merged(chat(), &empty))), "ask");
        let ended = outcome(&looks_again(&mut app, &merged(chat(), &changed)));
        assert_eq!(ended, reason);
        assert_eq!(step(&mut app, "a", judged("", json!({})), chat()), "ask", "{changed}");
    }
}

/// The first card was for another message in another chat. Nobody said yes to that one either.
#[test]
fn a_card_that_was_replaced_counts_as_a_no() {
    let (mut app, _) = shows_a_card(chat());
    let dad = json!({"window":"Dad","value":"Bye","fields":[{"name":"Nachricht","value":"Bye"}]});
    let card = common::find(&looks_again(&mut app, &merged(chat(), &dad)), "approval_show").unwrap().clone();
    app.answer(&card, false);
    assert_eq!(step(&mut app, "a", judged("", json!({})), chat()), "ask");
}

/// The clock in a window moves on while the person reads, and they say yes in the end.
#[test]
fn a_card_that_was_only_refreshed_is_no_no() {
    let (mut app, _) = shows_a_card(merged(chat(), &json!({"context":[{"name":"Text","value":"10:00"}]})));
    let later = merged(chat(), &json!({"context":[{"name":"Text","value":"10:01"}]}));
    let card = common::find(&looks_again(&mut app, &later), "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert_eq!(outcome(&app.seen("card", "", later)), "run");
    app.done("card");
    let hello = json!({"fields":[{"name":"Nachricht","value":"Hello"}]});
    let there = merged(merged(chat(), &json!({"value":"Hello"})), &hello);
    assert_eq!(step(&mut app, "a", judged("", hello), there), "run");
}

/// The text in the field changed while the card was there. The person never said yes to the first one.
#[test]
fn a_text_on_a_replaced_card_asks_again() {
    let (mut app, _) = shows_a_card(chat());
    let bye = json!({"value":"Bye","fields":[{"name":"Nachricht","value":"Bye"}]});
    let card = common::find(&looks_again(&mut app, &merged(chat(), &bye)), "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert_eq!(outcome(&app.seen("card", "", merged(chat(), &bye))), "run");
    app.done("card");
    // A text that was on neither card is a new one.
    let hello = json!({"fields":[{"name":"Nachricht","value":"Hello"}]});
    let there = merged(merged(chat(), &json!({"value":"Hello"})), &hello);
    assert_eq!(step(&mut app, "new", judged("", hello), there), "run");
    app.done("new");
    assert_eq!(step(&mut app, "a", judged("", json!({})), chat()), "ask");
}
