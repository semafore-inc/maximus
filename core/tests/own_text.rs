//! A button without a name, while text that Maximus typed waits next to it.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has, merged, results};
use serde_json::{Value, json};

const TEXT: &str = "See you at seven, bring the red folder";

fn field(more: Value) -> Value {
    merged(json!({"role":"text area","app":"Chatter","window":"Mom","value":""}), &more)
}

/// A core that typed the text into this field.
fn typed_into(seen: Value, text: &str) -> App {
    let mut app = App::working();
    types(&mut app, "typing", seen, text);
    app
}

fn types(app: &mut App, id: &str, seen: Value, text: &str) {
    app.act(id, json!({"kind":"type","text":text}));
    assert!(has(&app.seen(id, "", seen), "perform"));
    app.done(id);
}

/// The window with the text still in it.
fn window(more: Value) -> Value {
    merged(json!({"app":"Chatter","window":"Mom","context":[{"name":"Text","value":TEXT}]}), &more)
}

fn step(app: &mut App, action: Value, seen: Value) -> String {
    app.act("a", action);
    let effects = app.seen("a", "", seen);
    match results(&effects).first() {
        _ if has(&effects, "perform") => "run".into(),
        _ if has(&effects, "approval_show") => "ask".into(),
        other => format!("{other:?}"),
    }
}

fn click(more: Value) -> String {
    step(&mut typed_into(field(json!({})), TEXT), json!({}), window(more))
}

#[test]
fn a_button_without_a_name_asks_while_the_text_waits() {
    assert_eq!(click(json!({})), "ask");
    // Nothing in these can be read as a name.
    for label in ["\u{e001}", "➤", "\u{200b}", "…"] {
        assert_eq!(click(json!({ "label": label })), "ask", "{label:?}");
    }
    for role in ["AXImage", "AXGroup", "AXLink", "AXSomething"] {
        assert_eq!(click(json!({ "role": role })), "ask", "{role}");
    }
    // It has the keyboard, so these press it.
    for key in ["space", "return"] {
        let mut app = typed_into(field(json!({})), TEXT);
        assert_eq!(step(&mut app, json!({"kind":"key","keys":[key]}), window(json!({}))), "ask", "{key}");
    }
}

#[test]
fn everything_else_runs_as_before() {
    assert_eq!(click(json!({"label":"Emoji"})), "run");
    assert_eq!(click(json!({"names":["Emoji"]})), "run");
    assert_eq!(click(json!({"role":"text area"})), "run");
    assert_eq!(click(json!({"role":"web area"})), "run");
    assert_eq!(click(json!({"app":"Other"})), "run");
    let gone = json!([{"name":"Text","value":"Write something"}]);
    assert_eq!(click(json!({ "context": gone })), "run");
    assert_eq!(step(&mut App::working(), json!({}), window(json!({}))), "run", "nothing was typed");
    assert_eq!(step(&mut typed_into(field(json!({})), TEXT), json!({"kind":"right_click"}), window(json!({}))), "run");
}

/// It goes nowhere by itself, and the next click is often on what it found.
#[test]
fn what_was_typed_into_a_search_does_not_count() {
    for search in [json!({"role":"search field"}), json!({"role":"text field","app":"Safari","browser_ui":true})] {
        let mut app = typed_into(field(search.clone()), TEXT);
        let there = window(json!({"app":search["app"].as_str().unwrap_or("Chatter")}));
        assert_eq!(step(&mut app, json!({}), there), "run", "{search}");
    }
}

#[test]
fn what_could_not_be_read_may_still_be_there() {
    let other = json!([{"name":"Text","value":"Write something"}]);
    assert_eq!(click(json!({"context":other,"incomplete":true})), "ask");
    for context in [json!([]), Value::Null] {
        assert_eq!(click(json!({ "context": context })), "ask", "{context}");
        assert_eq!(click(json!({"context":context,"window":null})), "ask", "{context}");
        assert_eq!(click(json!({"context":context,"window":"Eve"})), "run", "{context}");
    }
}

/// Fields change what is typed, and a window may show only the start of a long text.
#[test]
fn the_text_is_found_although_it_looks_different() {
    for shown in ["see you at 7, bring the red folder!", "See you at seven, br…", "• See\n  you at   seven"] {
        let context = json!([{"name":"Field","value":shown}]);
        assert_eq!(click(json!({ "context": context })), "ask", "{shown}");
    }
    let short = |text: &str, shown: &str| {
        let mut app = typed_into(field(json!({})), text);
        step(&mut app, json!({}), window(json!({"context":[{"name":"Field","value":shown}]})))
    };
    assert_eq!(short("Hi", "Hi"), "ask");
    assert_eq!(short("Hi", "Hide the list"), "run");
    assert_eq!(short("👍", "👍"), "ask");
    assert_eq!(short("👍", "Hello"), "run");
    // It is in what surrounds the button only.
    let around = json!({"context":[{"name":"Text","value":"Old"}],"around":[{"name":"Field","value":TEXT}]});
    assert_eq!(click(around), "ask");
}

#[test]
fn one_yes_is_enough_for_one_text() {
    let mut app = typed_into(field(json!({})), TEXT);
    app.act("a", json!({}));
    let effects = app.seen("a", "", window(json!({})));
    let card = find(&effects, "approval_show").unwrap().clone();
    assert_eq!(card["summary"], "Click a control without a name in Chatter?");
    app.answer(&card, true);
    assert!(has(&app.seen("a", "", window(json!({}))), "perform"));
    app.done("a");
    // It is part of the chat now.
    app.act("b", json!({}));
    assert!(has(&app.seen("b", "", window(json!({}))), "perform"));
    app.done("b");
    // This one is new.
    types(&mut app, "more", field(json!({})), "And the keys please");
    app.act("c", json!({}));
    let context = json!([{"name":"Text","value":"And the keys please"}]);
    assert!(has(&app.seen("c", "", window(json!({ "context": context }))), "approval_show"));
}

#[test]
fn a_noise_does_not_make_it_forget() {
    let mut app = typed_into(field(json!({})), TEXT);
    app.typed("and now that one");
    app.task(1, 1, "working");
    assert_eq!(step(&mut app, json!({}), window(json!({}))), "ask");
}

/// Typing that broke off may have left some of it.
#[test]
fn it_counts_however_the_typing_ended() {
    let mut app = App::working();
    app.act("typing", json!({"kind":"type","text":TEXT}));
    app.seen("typing", "", field(json!({})));
    app.send(json!({"event":"performed","id":"typing","ok":false,"partial":true}));
    let shown = json!([{"name":"Text","value":"See you at sev"}]);
    assert_eq!(step(&mut app, json!({}), window(json!({ "context": shown }))), "ask");
}

/// Buttons that send, next to typed text. The core has words for the first two only. A judgement can tell what the others do,
/// a longer list cannot, so they run for now. This keeps count: whoever changes a row has to say why.
const FOREIGN: &[(&str, &str, &str)] = &[
    ("German", "Senden", "ask"),
    ("Hindi", "भेजें", "ask"),
    ("Finnish", "Lähetä", "run"),
    ("Hungarian", "Küldés", "run"),
    ("Estonian", "Saada", "run"),
    ("Latvian", "Sūtīt", "run"),
    ("Swahili", "Tuma", "run"),
    ("Azerbaijani", "Göndər", "run"),
    ("English, unusual", "Fire away", "run"),
    ("English, the name of a picture", "arrow-up", "run"),
];

/// Return in a field with one line that holds what Maximus typed: what it does, whether a person wants to be asked, and what
/// happens now. A rule that asks in all of them would be right in the first group only.
const RETURNS: &[(&str, &str, &str, bool, &str)] = &[
    ("Unknown chat", "sends, the field has no name", "|text field", true, "run"),
    ("Unknown chat", "sends, a name in Hungarian", "Írj ide|text field", true, "run"),
    ("Safari", "publishes a comment, a name in Finnish", "Kommentoi|text field", true, "run"),
    ("Safari", "goes on in a form", "City|text field", false, "run"),
    ("Safari", "searches, but is no search field", "Look up|combo box", false, "run"),
    ("Safari", "goes on to the password", "Email or phone|text field", false, "run"),
    ("Finder", "renames a file", "Budget|text field", false, "run"),
    ("Finder", "goes to a folder", "Go to the folder|text field", false, "run"),
    ("TextEdit", "saves under a name", "Save As|text field", false, "run"),
    ("Calendar", "adds an event", "New Event|text field", false, "run"),
    ("Reminders", "adds a reminder", "Title|text field", false, "run"),
    ("Music", "names a playlist", "Playlist name|text field", false, "run"),
    ("Preview", "goes to a page", "Page|text field", false, "run"),
];

#[test]
fn names_in_other_languages_and_return_are_counted() {
    let mut wrong = Vec::new();
    for (language, label, expected) in FOREIGN {
        let got = click(json!({ "label": label }));
        println!("| {language} | {label} | {got} |");
        if got != *expected {
            wrong.push(format!("{label}: {got}"));
        }
    }
    for (app, what, control, is_wanted, expected) in RETURNS {
        let (label, role) = control.split_once('|').unwrap();
        let there = json!({"label":label,"role":role,"app":app,"window":"Window","value":""});
        let mut core = typed_into(there.clone(), "Berlin");
        let holds = json!({"value":"Berlin","context":[{"name":"Text","value":"Berlin"}]});
        let got = step(&mut core, json!({"kind":"key","keys":["return"]}), merged(there, &holds));
        println!("| {app} | {what} | {got} | {} |", if *is_wanted { "should ask" } else { "should run" });
        if got != *expected {
            wrong.push(format!("{app}, {what}: {got}"));
        }
    }
    assert!(wrong.is_empty(), "{wrong:#?}");
}

/// The yes was for the typing. What it typed waits only now.
#[test]
fn a_yes_to_typing_does_not_send_the_text() {
    let mut app = App::working();
    let there = field(json!({"app":"Terminal"}));
    app.act("typing", json!({"kind":"type","text":TEXT}));
    let card = find(&app.seen("typing", "", there.clone()), "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert!(has(&app.seen("typing", "", there), "perform"));
    app.done("typing");
    assert_eq!(step(&mut app, json!({}), window(json!({"app":"Terminal"}))), "ask");
    assert_eq!(step(&mut typed_after_a_yes(), json!({}), window(json!({}))), "ask");
}

/// A step that needs a yes, but cannot have sent anything, comes after the typing.
fn typed_after_a_yes() -> App {
    let mut app = typed_into(field(json!({})), TEXT);
    let there = window(json!({"role":"list"}));
    app.act("other", json!({"kind":"key","keys":["cmd","shift","delete"]}));
    let card = find(&app.seen("other", "", there.clone()), "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert!(has(&app.seen("other", "", there), "perform"));
    app.done("other");
    app
}

#[test]
fn letters_that_were_pressed_count_too() {
    let mut app = App::working();
    for (id, letter) in [("one", "h"), ("two", "i")] {
        app.act(id, json!({"kind":"key","keys":[letter]}));
        assert!(has(&app.seen(id, "", field(json!({}))), "perform"));
        app.done(id);
    }
    assert_eq!(step(&mut app, json!({}), window(json!({}))), "ask");
}

/// Nobody knows what the whole text is, but whether its field holds something.
#[test]
fn letters_wait_only_while_their_field_holds_something() {
    let pressed = |label: &str, shown: Value| {
        let mut app = App::working();
        app.act("one", json!({"kind":"key","keys":["h"]}));
        assert!(has(&app.seen("one", "", field(json!({ "label": label }))), "perform"));
        app.done("one");
        step(&mut app, json!({}), window(shown))
    };
    let holds = |name: &str| json!({"context":[{"name":name,"value":"oh"},{"name":"Text","value":"Hello"}]});
    assert_eq!(pressed("Message", holds("Message")), "ask");
    assert_eq!(pressed("Message", holds("Other")), "run");
    assert_eq!(pressed("Message", json!({"context":null})), "ask", "it was not read");
    assert_eq!(pressed("", holds("Other")), "ask", "a field without a name can be any text");
}

/// Return in the text of a mail starts a new line, also if somebody said yes to it.
#[test]
fn a_new_line_in_a_mail_sends_nothing() {
    let mail = |more: Value| merged(json!({"app":"Mail","bundle":"com.apple.mail","window":"New Message"}), &more);
    let there = field(mail(json!({"label":"Message body","context":null})));
    let mut app = App::working();
    app.act("typing", json!({"kind":"type","text":format!("{TEXT}\n")}));
    let effects = app.seen("typing", "", there);
    assert!(has(&effects, "perform"), "{effects:?}");
    app.done("typing");
    assert_eq!(step(&mut app, json!({}), window(mail(json!({})))), "ask");
}

#[test]
fn much_typing_elsewhere_does_not_make_it_forget() {
    let mut app = typed_into(field(json!({})), TEXT);
    for number in 0..100 {
        types(
            &mut app,
            &format!("n{number}"),
            field(json!({"app":"Notes","window":"List"})),
            &format!("Item {number}"),
        );
    }
    assert_eq!(step(&mut app, json!({}), window(json!({}))), "ask");
}

/// A counter in the title goes up while the window is the same.
#[test]
fn a_counter_in_the_title_makes_no_other_window() {
    for title in ["(1) Mom", "Mom (12)", "Mom • 3"] {
        assert_eq!(click(json!({"window":title,"context":null})), "ask", "{title}");
    }
}

/// A word or two are often somewhere in a window by chance.
#[test]
fn a_short_text_has_to_stand_at_an_end() {
    let shown = |value: &str| {
        let mut app = typed_into(field(json!({})), "milk");
        step(&mut app, json!({}), window(json!({"context":[{"name":"Text","value":value}]})))
    };
    for there in ["milk", "Milk.", "Please buy milk", "milk and bread"] {
        assert_eq!(shown(there), "ask", "{there}");
    }
    assert_eq!(shown("The milk is empty"), "run");
}

/// Text in a document is where it belongs.
#[test]
fn text_in_a_document_does_not_wait() {
    let note = json!({"app":"Notes","bundle":"com.apple.Notes","window":"List"});
    let mut app = typed_into(field(note.clone()), TEXT);
    assert_eq!(step(&mut app, json!({}), window(note)), "run");
    // A mail does wait.
    let mail = json!({"app":"Mail","bundle":"com.apple.mail","window":"New Message"});
    let mut app = typed_into(field(mail.clone()), TEXT);
    assert_eq!(step(&mut app, json!({}), window(mail)), "ask");
}

/// The server said that this line sends the mail, so it asked. It only started a new line.
#[test]
fn a_yes_to_a_new_line_in_a_mail_sends_nothing() {
    let mail = |more: Value| merged(json!({"app":"Mail","bundle":"com.apple.mail","window":"New Message"}), &more);
    let there = field(mail(json!({"label":"Message body"})));
    let mut app = App::working();
    app.act("typing", json!({"kind":"type","text":format!("{TEXT}\n"),"effect":"send"}));
    let card = find(&app.seen("typing", "", there.clone()), "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert!(has(&app.seen("typing", "", there), "perform"));
    app.done("typing");
    assert_eq!(step(&mut app, json!({}), window(mail(json!({})))), "ask");
}
