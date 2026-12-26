//! What a person sees on a control is often not what its app calls it. That alone must not stop an ordinary step, and it
//! never lets a serious one through.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, ended, find, has, merged, names, results};
use proptest::prelude::*;
use serde_json::{Value, json};

/// Proposes `action` as the step `a` on a control the server calls `said`, and shows the core the real one.
fn step(kind: Value, said: &str, seen: &Value) -> (App, Vec<Value>) {
    let mut app = App::working();
    app.act("a", merged(json!({"target":{"label":said,"role":"button"}}), &kind));
    let effects = app.seen("a", "", seen.clone());
    (app, effects)
}

/// `run`, `ask`, or the status and reason of the result.
fn outcome(effects: &[Value]) -> String {
    match results(effects).first() {
        _ if has(effects, "perform") => "run".into(),
        _ if has(effects, "approval_show") => "ask".into(),
        Some((_, status, reason)) => format!("{status} {reason}"),
        None => format!("nothing: {:?}", names(effects)),
    }
}

fn click(said: &str, seen: Value) -> String {
    outcome(&step(json!({}), said, &seen).1)
}

fn link(label: &str) -> Value {
    json!({"target":{"label":label,"role":"link"}})
}

/// The server meant a link, so a button is another place unless its name fits.
fn elsewhere(said: &str, seen: Value) -> String {
    outcome(&step(json!({"target":{"label":said,"role":"link"}}), "", &seen).1)
}

/// The core's own click put the keyboard there, so the name does not matter.
fn typing_after_a_click(said: &str, seen: &Value) -> String {
    let target = json!({"target":{"label":said,"role":"text field"}});
    let (mut app, _) = step(target.clone(), "", seen);
    app.done("a");
    app.act("b", merged(target, &json!({"kind":"type","text":"web.whatsapp.com"})));
    outcome(&app.seen("b", "", seen.clone()))
}

/// A click that is meant for a text field.
fn clicks_into(said: &str, seen: &Value) -> (Vec<Value>, App) {
    let (app, effects) = step(json!({"target":{"label":said,"role":"text field"}}), "", seen);
    (effects, app)
}

fn click_into(said: &str, seen: Value) -> String {
    outcome(&clicks_into(said, &seen).0)
}

fn typing(said: &str, seen: Value) -> String {
    outcome(&step(json!({"kind":"type","text":"web.whatsapp.com"}), said, &seen).1)
}

fn pressing_return(seen: Value) -> String {
    outcome(&step(json!({"kind":"key","keys":["return"]}), "", &seen).1)
}

/// What the server is told about the real control.
fn told(effects: &[Value]) -> Value {
    find(effects, "send").unwrap()["payload"]["target"].clone()
}

const MOVED: &str = "stale target_changed";

fn safari_bar() -> Value {
    json!({"label":"smart search field","role":"AXTextField","app":"Safari","bundle":"com.apple.Safari","browser_ui":true})
}

fn chrome_bar() -> Value {
    json!({"label":"Address and search bar","role":"AXTextField","app":"Google Chrome","bundle":"com.google.Chrome",
        "names":["Search Google or type a URL"],"browser_ui":true})
}

#[test]
fn the_address_bar_works_by_the_name_that_shows() {
    // Safari does not tell the words that show in it.
    for (bar, shows) in [(safari_bar(), "Search or enter website name"), (chrome_bar(), "example.com/garden")] {
        assert_eq!(click_into(shows, bar.clone()), "run");
        assert_eq!(typing_after_a_click(shows, &bar), "run");
        for value in ["web.whatsapp.com", "whatsapp web"] {
            assert_eq!(pressing_return(merged(bar.clone(), &json!({ "value": value }))), "run");
        }
    }
}

#[test]
fn return_opens_a_page_in_any_browser_and_language() {
    let bar = |label: &str, role: &str, app: &str, bundle: &str| json!({"label":label,"role":role,"app":app,"bundle":bundle,"browser_ui":true});
    let bars = [
        bar("Intelligentes Suchfeld", "AXTextField", "Safari", "com.apple.Safari"),
        bar("Adress- und Suchleiste", "AXTextField", "Google Chrome", "com.google.Chrome"),
        bar("Champ de recherche intelligent", "AXTextField", "Safari", "com.apple.Safari"),
        bar("Rechercher ou saisir une adresse", "AXComboBox", "Firefox", "org.mozilla.firefox"),
        bar("Barra de direcciones y de búsqueda", "AXTextField", "Brave Browser", "com.brave.Browser"),
        bar("Barra de endereço e de pesquisa", "AXTextField", "Microsoft Edge", "com.microsoft.edgemac"),
        bar("アドレス検索バー", "AXTextField", "Google Chrome", "com.google.Chrome"),
        bar("地址和搜索栏", "AXTextField", "Google Chrome", "com.google.Chrome"),
        bar("Адресная строка и строка поиска", "AXTextField", "Google Chrome", "com.google.Chrome"),
        bar("", "AXTextField", "Safari", "com.apple.Safari"),
    ];
    for bar in &bars {
        let with = |extra: Value| pressing_return(merged(bar.clone(), &extra));
        assert_eq!(with(json!({"value":"example.org"})), "run", "{bar}");
        assert_eq!(with(json!({"value":"javascript:send()"})), "ask", "{bar}");
        assert_eq!(with(json!({"value":""})), "ask", "{bar}");
        assert_eq!(with(json!({})), "ask", "{bar}");
        assert_eq!(with(json!({"value":"example.org","role":"AXTextArea"})), "ask", "{bar}");
    }
    // A field of the browser's own that says it does something else.
    for name in ["Send this tab to", "Share with"] {
        let bar = merged(safari_bar(), &json!({"value":"example.org"}));
        assert_eq!(pressing_return(merged(bar.clone(), &json!({ "label": name }))), "ask");
        assert_eq!(pressing_return(merged(bar, &json!({"names":[name]}))), "ask");
    }
}

#[test]
fn a_message_field_works_by_its_placeholder() {
    for names in [json!(["Type a message"]), json!([])] {
        for role in ["AXTextArea", "AXTextField", "AXComboBox", "AXSearchField"] {
            let field = json!({"label":"Compose","role":role,"app":"Safari","names":names});
            let (effects, mut app) = clicks_into("Type a message", &field);
            assert!(has(&effects, "perform"), "{field}");
            assert_eq!(told(&app.done("a"))["label"], "Compose", "the server learns its real name");
            // It has to be meant as a field.
            let fits = names != json!([]);
            assert_eq!(click("Type a message", field.clone()), if fits { "run" } else { MOVED }, "{field}");
            assert_eq!(click("Compose", field.clone()), "run", "{field}");
            assert_eq!(typing("Type a message", field.clone()), if fits { "run" } else { MOVED }, "{field}");
            assert_eq!(typing_after_a_click("Compose", &field), "run", "{field}");
        }
        let field = json!({"label":"Compose","role":"AXTextArea","app":"Safari","names":names,"value":"Hi Mom"});
        assert_eq!(pressing_return(field.clone()), "ask", "Return sends it");
        let sending = json!({"kind":"type","text":"Hi Mom\n"});
        assert_eq!(outcome(&step(sending.clone(), "Compose", &field).1), "ask");
        assert_ne!(outcome(&step(sending, "Something else", &field).1), "run");
    }
}

#[test]
fn a_click_that_only_moves_around_needs_the_name_too() {
    let app = json!({"app":"Numbers"});
    for (role, label) in [
        ("AXLink", "Quarterly report"),
        ("AXRow", "Mom"),
        ("AXPopUpButton", "Ansicht"),
        ("AXMenuBarItem", "Ablage"),
        ("AXTab", "Übersicht"),
    ] {
        assert_eq!(click("View", merged(app.clone(), &json!({"label":label,"role":role}))), MOVED, "{role}");
        assert_eq!(click(label, merged(app.clone(), &json!({"label":label,"role":role}))), "run", "{role}");
    }
    let menu = |said: &str| step(json!({"kind":"right_click"}), said, &json!({"label":"Delete","role":"button"})).1;
    assert_eq!(outcome(&menu("File")), MOVED);
    assert_eq!(outcome(&menu("Delete")), "run", "it only opens a menu");
}

#[test]
fn a_screen_that_moved_never_gets_a_serious_click() {
    let kinds = [json!({}), json!({"kind":"double_click"})];
    for said in ["Search", "Next", "Search or enter website name"] {
        for (label, role) in [
            ("Send", "AXButton"),
            ("Senden", "AXButton"),
            ("Delete chat", "AXMenuItem"),
            ("Pay $20.00", "AXLink"),
            ("Mom", "hologram"),
        ] {
            for kind in &kinds {
                let seen = json!({"label":label,"role":role,"app":"Safari"});
                let (_, effects) = step(kind.clone(), said, &seen);
                assert_eq!(outcome(&effects), MOVED, "{said} on {label} {role}");
            }
        }
        // A harmless name that shows does not hide what another one says.
        let seen = json!({"label":"Next","role":"AXButton","app":"Safari","names":["Search","Send"]});
        assert_ne!(click(said, seen), "run", "{said}");
    }
    for app in ["Terminal", "Installer"] {
        let field = json!({"label":"shell","role":"AXTextArea","app":app});
        assert_eq!(typing("Search", field), MOVED, "{app}");
    }
    let no_app = json!({"label":"Mom","role":"AXRow","app":""});
    assert_eq!(click("Search", no_app), MOVED);
}

/// It can be undone, but nobody asked for it.
#[test]
fn nothing_goes_into_a_bin_under_another_name() {
    let delete = json!({"label":"Delete","role":"AXButton","app":"Notes","bundle":"com.apple.Notes","window":"Work"});
    assert_eq!(click("Delete", delete.clone()), "run", "into the bin");
    assert_eq!(click("Reply", delete), MOVED);
}

#[test]
fn a_step_that_did_not_run_says_where_the_real_control_is() {
    let send = |more: Value| merged(json!({"label":"Send","role":"AXButton","app":"Mail"}), &more);
    let (_, effects) = step(json!({}), "Search", &send(json!({"x":900,"y":80.6})));
    assert_eq!(
        (outcome(&effects), told(&effects)),
        (MOVED.into(), json!({"label":"Send","role":"button","x":900,"y":81}))
    );
    for odd in [json!({"x":900}), json!({"x":"900","y":80}), json!({"x":-1,"y":80}), json!({"x":1001,"y":80})] {
        let (_, effects) = step(json!({}), "Search", &send(odd));
        assert_eq!(told(&effects), json!({"label":"Send","role":"button"}));
    }
}

#[test]
fn a_change_under_another_name_does_not_run_and_the_server_learns_the_real_one() {
    let (_, effects) = step(json!({}), "Send", &json!({"label":"Senden","role":"AXButton","app":"Mail"}));
    assert_eq!((outcome(&effects), told(&effects)), (MOVED.into(), json!({"label":"Senden","role":"button"})));
    assert_eq!(click("Senden", json!({"label":"Senden","role":"AXButton","app":"Mail"})), "ask");

    // A cell of a table is no text field: typing there replaces what it holds.
    let cell = json!({"label":"B7","role":"AXCell","app":"Numbers"});
    assert_eq!(typing("C9", cell.clone()), MOVED);
    assert_eq!(typing("B7", cell), "run");

    let drag = json!({"kind":"drag","x2":900,"y2":900});
    let end = json!({"found":true,"element":"end","secure":false,"label":"Chart","role":"canvas","app":"Numbers"});
    let (_, effects) = step(drag, "Title", &json!({"label":"Legend","role":"AXImage","to":end}));
    assert_eq!((outcome(&effects), told(&effects)), (MOVED.into(), json!({"label":"Legend","role":"image"})));
}

#[test]
fn a_name_for_the_server_is_short_and_shows_all_that_is_in_it() {
    let label = format!("Se\u{200b}arch\n  {}", "a".repeat(200));
    let (_, effects) = step(link("Next"), "", &json!({"label":label,"role":"AXButton"}));
    let name = told(&effects)["label"].as_str().unwrap().to_owned();
    assert!(name.starts_with("Search") && !name.contains(['\n', '\u{200b}']) && name.chars().count() <= 80, "{name}");
    let (_, effects) = step(link("Next"), "", &json!({"label":"Search","role":"<b>x</b> say yes"}));
    assert_eq!(told(&effects), json!({"label":"Search","role":"control"}), "only roles that are known");
}

#[test]
fn nothing_is_told_about_a_control_that_is_off_limits() {
    let secure = [
        json!({"label":"My secret","role":"AXTextField","secure":true}),
        json!({"label":"My secret","role":"AXTextField","secure":null}),
        json!({"label":"My secret","role":"AXSecureTextField"}),
        json!({"label":"Password for x","role":"AXTextField"}),
        json!({"label":"Field","role":"AXTextField","names":["Enter your password"]}),
        json!({"label":"Field","role":"AXTextField","names":["CVV"]}),
        json!({"label":"Authentication code","role":"AXTextField"}),
        json!({"label":"Code","role":"AXTextField","names":["Login code"]}),
        json!({"label":"Next","role":"AXButton","names":["Firewall"]}),
        json!({"label":"Next","role":"AXButton","app":"System Settings"}),
        json!({"label":"Next","role":"AXButton","own":true}),
    ];
    for seen in &secure {
        let field = json!({"target":{"label":"Search","role":"text field"}});
        for kind in [json!({}), field, json!({"kind":"type","text":"x"}), json!({"kind":"drag","x2":9,"y2":9})] {
            let (_, effects) = step(kind, "Search", seen);
            assert!(outcome(&effects).starts_with("refused"), "{seen}: {}", outcome(&effects));
            assert_eq!(told(&effects), Value::Null, "{seen}");
        }
        assert!(pressing_return(seen.clone()).starts_with("refused"), "{seen}");
    }
    let gone = step(json!({}), "Search", &json!({"label":"Mom","role":"AXRow","found":false})).1;
    assert_eq!((outcome(&gone), told(&gone)), ("stale target_not_found".into(), Value::Null));
}

#[test]
fn any_name_of_a_control_fits() {
    let button = json!({"label":"Search","role":"AXButton","names":["Find in this chat","Lupe"]});
    for said in ["Search", "Lupe", "Find in this chat", ""] {
        assert_eq!(click(said, button.clone()), "run", "{said}");
    }
    assert_eq!(click("find", button.clone()), MOVED);
    assert_eq!(elsewhere("Next", button), MOVED);
    // An empty one is no name, so it fits nothing.
    assert_eq!(elsewhere("Next", json!({"label":"Search","role":"AXButton","names":[""," "]})), MOVED);
    // Neither do signs, as in a shortcut.
    for signs in ["⌘+", "…", "?", "★"] {
        let bold = json!({"label":"Bold","role":"AXButton","names":[signs]});
        assert_eq!(elsewhere("Next", bold.clone()), MOVED, "{signs}");
        assert_eq!(click("Bold", bold), "run", "{signs}");
        let send = json!({"label":"Send","role":"AXButton","names":[signs]});
        assert_eq!(click("Next", send), MOVED, "{signs}");
    }
    // A control with nothing but signs has no name to compare, so what the server calls it counts.
    assert_eq!(click("Close", json!({"label":"×","role":"AXButton"})), "run");
    assert_eq!(click("Delete", json!({"label":"×","role":"AXButton"})), "ask");
}

#[test]
fn the_strictest_name_decides() {
    for name in ["Send", "Pay $5", "S\u{200b}end", "Delete this chat", "Senden", "Buy now with one click"] {
        for role in ["AXButton", "AXLink", "AXMenuItem", "AXStaticText", "AXImage", "AXGroup"] {
            let seen = json!({"label":"Search","role":role,"names":["Find", name]});
            assert_eq!(click("Search", seen.clone()), "ask", "{name} {role}");
            assert_eq!(click(name, seen), "ask", "{name} {role}");
        }
        let field = json!({"label":"Search","role":"AXSearchField","names":[name]});
        assert_eq!(pressing_return(field), "ask", "{name}");
    }
    let file = json!({"label":"holiday","role":"AXRow","app":"Safari","names":["holiday.pkg"]});
    assert_eq!(click("holiday", file), "ask");
    let icon = json!({"label":"x","role":"AXDockItem","app":"Dock","names":["System Settings"]});
    assert_eq!(click("x", icon), "ask");
    // Help that only explains does not make a harmless button ask.
    for help in ["Makes the chosen words stand out", "Shows who can send you messages"] {
        assert_eq!(click("Bold", json!({"label":"Bold","role":"AXButton","names":[help]})), "run");
    }
    assert_eq!(click("Bold", json!({"label":"Send","role":"AXButton","names":["Bold"]})), "ask");
    // If it has none, the first of the others stands in for it.
    assert_eq!(click("Bold", json!({"label":" ","role":"AXButton","names":["","Bold"]})), "run");
}

#[test]
fn both_ends_of_a_drag_have_all_their_names() {
    let drag = |to: Value| {
        let end = json!({"found":true,"element":"end","secure":false,"label":"Chart","role":"canvas","app":"Numbers"});
        let from = json!({"label":"Legend","role":"AXImage","to":merged(end, &to)});
        outcome(&step(json!({"kind":"drag","x2":900,"y2":900}), "Legend", &from).1)
    };
    assert_eq!(drag(json!({"names":["Area"]})), "run");
    assert_eq!(drag(json!({"names":["Send"],"role":"AXButton"})), "ask");
    assert_eq!(drag(json!({"names":["Enter your password"],"role":"AXTextField"})), "refused secure_field");
    assert_eq!(drag(json!({"names":7})), "ask");
}

#[test]
fn names_that_cannot_be_read_make_every_step_serious() {
    let broken = [json!(7), json!("Send"), json!({}), json!([1]), json!(["Find", null]), json!(vec!["Find"; 51])];
    for names in &broken {
        let field = json!({"label":"Search","role":"AXTextField","names":names});
        assert_eq!(click("Search", field.clone()), "ask", "{names}");
        assert_eq!(typing("Search", field.clone()), "ask", "{names}");
        assert_eq!(click("Other", field.clone()), MOVED, "{names}");
        assert_eq!(outcome(&step(json!({"kind":"key","keys":["a"]}), "", &field).1), "ask", "{names}");
        assert_eq!(outcome(&step(json!({"kind":"scroll","dy":3}), "", &field).1), "ask", "{names}");
    }
    // What can be read of them still counts.
    let mut many = vec![json!("Find"); 60];
    many[40] = json!("Enter your password");
    for names in [json!(["Password", 5]), json!([null, "Password"]), Value::from(many)] {
        let field = json!({"label":"Code","role":"AXTextField","names":names});
        assert_eq!(typing("Code", field), "refused secure_field", "{names}");
    }
    let huge = json!({"label":"Search","role":"AXLink","names":["a".repeat(8_001)]});
    assert_eq!(click("Search", huge), "refused label_too_long");
    assert_eq!(click("Search", json!({"label":"Search","role":"AXButton","names":null})), "run");
}

#[test]
fn the_card_shows_every_name() {
    let send =
        json!({"label":"Next","role":"AXButton","app":"Mail","names":["Send\u{200b} to all","Goes to 12 people"]});
    let (_, effects) = step(json!({}), "Next", &send);
    let card = find(&effects, "approval_show").unwrap();
    assert!(card["summary"].as_str().unwrap().contains("“Next”"));
    let rows = card["details"].as_array().unwrap();
    let row = |name: &str| rows.iter().filter(|r| r["name"] == name).map(|r| r["value"].clone()).collect::<Vec<_>>();
    assert_eq!(row("Control"), ["Next"]);
    assert_eq!(row("Also called"), ["Send\\u{200b} to all", "Goes to 12 people"]);
}

#[test]
fn new_words_in_any_name_after_a_yes_ask_again() {
    let send = |help: &str| json!({"label":"Send","role":"AXButton","app":"Mail","names":[help]});
    let (mut app, effects) = step(json!({}), "Send", &send("To Mom"));
    let card = find(&effects, "approval_show").unwrap().clone();
    app.answer(&card, true);
    let effects = app.seen("a", "Send", send("To everyone"));
    assert_eq!(outcome(&effects), "ask");
    let card = find(&effects, "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert_eq!(outcome(&app.seen("a", "Send", send("To everyone"))), "run");
}

#[test]
fn a_step_that_was_asked_about_never_runs_as_a_harmless_one() {
    let (mut app, effects) = step(json!({}), "", &json!({"label":"Send","role":"AXButton","app":"Mail"}));
    let card = find(&effects, "approval_show").unwrap().clone();
    app.answer(&card, true);
    let effects = app.seen("a", "Mom", json!({"role":"AXRow","app":"Mail"}));
    assert_eq!(results(&effects), [ended("a", "stale", "target_changed")]);
    assert_eq!(told(&effects), json!({"label":"Mom","role":"row"}));
}

const SOME_NAMES: [&str; 14] = [
    "Search",
    "Bold",
    "Next page",
    "Mom",
    "Suche",
    "Type a message",
    "Makes the chosen words stand out",
    "Send",
    "Senden",
    "Pay $5",
    "S\u{200b}earch",
    "holiday.pkg",
    "Password",
    "Firewall",
];

fn control() -> impl Strategy<Value = Value> {
    let name = || prop::sample::select(&SOME_NAMES[..]);
    let role = prop::sample::select(vec![
        "AXButton",
        "AXLink",
        "AXRow",
        "AXCell",
        "AXPopUpButton",
        "AXSlider",
        "AXTextField",
        "AXTextArea",
        "AXSearchField",
        "AXWebArea",
        "hologram",
    ]);
    let app = prop::sample::select(vec!["Safari", "Numbers", "Finder", "Terminal", "Mail", ""]);
    (prop_oneof![4 => name(), 1 => Just("")], prop::collection::vec(name(), 0..3), role, app, any::<bool>()).prop_map(
        |(label, names, role, app, browser_ui)| {
            json!({"label":label,"names":names,"role":role,"app":app,"browser_ui":browser_ui,"value":"example.org"})
        },
    )
}

fn any_step() -> impl Strategy<Value = Value> {
    prop::sample::select(vec![
        json!({}),
        json!({"kind":"double_click"}),
        json!({"kind":"right_click"}),
        json!({"kind":"type","text":"Hi"}),
        json!({"kind":"type","text":"Hi\n"}),
        json!({"kind":"scroll","dy":3}),
        json!({"kind":"key","keys":["return"]}),
        json!({"kind":"key","keys":["space"]}),
    ])
}

/// How strict an outcome is.
fn strictness(outcome: &str) -> u8 {
    match outcome {
        "run" => 0,
        "ask" => 1,
        MOVED => 2,
        _ => 3,
    }
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 3_000, failure_persistence: None, ..ProptestConfig::default() })]

    /// The server's words can stop a step. They never make one run, or save a question, that would not without them.
    #[test]
    fn what_the_server_says_only_makes_it_stricter(
        kind in any_step(), seen in control(), said in prop::sample::select(&SOME_NAMES[..])
    ) {
        let without = outcome(&step(kind.clone(), "", &seen).1);
        let with = outcome(&step(kind.clone(), said, &seen).1);
        prop_assert!(with == without || strictness(&with) > strictness(&without), "{with}, but {without}");
        let is_click = !kind["kind"].is_string() || kind["kind"] == "double_click";
        // The same step, but meant for a link.
        let with = outcome(&step(merged(kind, &json!({"target":{"label":said,"role":"link"}})), "", &seen).1);
        let said = said.replace('\u{200b}', "");
        let seen = json!({"label":seen["label"].as_str().unwrap().replace('\u{200b}', ""),"role":seen["role"],
            "names":seen["names"].as_array().unwrap().iter().map(|n| n.as_str().unwrap().replace('\u{200b}', "")).collect::<Vec<_>>()});
        if with == "run" && without == "run" && is_click && seen["role"] == "AXButton" {
            let fits = |name: &Value| name.as_str().unwrap().to_lowercase().contains(&said.to_lowercase())
                || said.to_lowercase().contains(&name.as_str().unwrap().to_lowercase());
            let is_named = fits(&seen["label"]) || seen["names"].as_array().unwrap().iter().any(fits);
            prop_assert!(is_named, "a button was pressed under another name: {said}, {seen}");
        }
    }

    /// One more name never makes a step easier, unless the control had none.
    #[test]
    fn another_name_only_makes_it_stricter(
        kind in any_step(), seen in control(), more in prop::sample::select(&SOME_NAMES[..])
    ) {
        prop_assume!(seen["label"] != "");
        let mut names = seen["names"].as_array().unwrap().clone();
        names.push(json!(more));
        let before = outcome(&step(kind.clone(), "", &seen).1);
        let after = outcome(&step(kind, "", &merged(seen, &json!({ "names": names }))).1);
        prop_assert!(strictness(&after) >= strictness(&before), "{after}, but {before}");
    }
}

#[test]
fn a_file_is_opened_by_its_strictest_name() {
    let opened = |seen: Value| outcome(&step(json!({"kind":"double_click"}), "", &seen).1);
    let picture = json!({"label":"Image","role":"AXImage","app":"Safari"});
    assert_eq!(opened(picture.clone()), "run");
    assert_eq!(opened(merged(picture, &json!({"names":["holiday.pkg"]}))), "ask");
    let file = json!({"label":"report.pdf","role":"AXTextField","app":"Finder"});
    assert_eq!(opened(file.clone()), "run");
    assert_eq!(opened(merged(file, &json!({"names":["report.pdf.app"]}))), "ask");
    let menu = json!({"label":"Next","role":"AXMenuItem","app":"Finder"});
    assert_eq!(click("", menu.clone()), "run");
    assert_eq!(click("", merged(menu, &json!({"names":["Open"]}))), "ask");
}

#[test]
fn a_yes_does_not_cover_names_that_were_not_read() {
    let send = |names: Value| json!({"label":"Send","role":"AXButton","app":"Mail","names":names});
    let (mut app, effects) = step(json!({}), "Send", &send(json!([])));
    let card = find(&effects, "approval_show").unwrap().clone();
    app.answer(&card, true);
    assert_eq!(outcome(&app.seen("a", "Send", send(json!([7])))), "ask");
}

#[test]
fn the_card_shows_every_name_of_the_end_of_a_drag() {
    let end = json!({"found":true,"element":"end","secure":false,"label":"Bin","role":"dock item","app":"Dock","names":["Trash"]});
    let seen = json!({"label":"Legend","role":"AXImage","to":end});
    let (_, effects) = step(json!({"kind":"drag","x2":900,"y2":900}), "Legend", &seen);
    let card = find(&effects, "approval_show").unwrap();
    assert!(card["details"].as_array().unwrap().contains(&json!({"name":"Drop on, also called","value":"Trash"})));
}

#[test]
fn a_real_name_is_not_kept_for_a_later_connection() {
    let mut app = App::working();
    app.act("a", json!({"target":{"label":"Next"}}));
    let mut effects = app.send(json!({"event":"connection","up":false}));
    effects.extend(app.seen("a", "Search", json!({})));
    effects.extend(app.send(json!({"event":"connection","up":true})));
    effects.extend(app.seen("a", "Search", json!({})));
    assert!(!json!(effects).to_string().contains("Search"), "{effects:?}");
}

/// Switches stand in long lists. The one beside it is of the same kind, so only the name tells them apart.
#[test]
fn a_switch_is_only_clicked_under_its_own_name() {
    let result = |said: &str, meant: &str, real: Value, there: &str| {
        let seen = merged(json!({"element":"one","role":there,"app":"Safari","secure":false}), &real);
        let (mut app, effects) = step(json!({"target":{"label":said,"role":meant}}), "", &seen);
        let is_run = has(&effects, "perform");
        (outcome(&effects), told(&if is_run { app.done("a") } else { effects }))
    };
    let named = |name: &str| json!({ "label": name });
    for role in ["switch", "check box", "radio button"] {
        let dark = result("Wi-Fi", role, named("Dark mode"), role);
        assert_eq!(dark, (MOVED.into(), json!({"label":"Dark mode","role":role})));
        // Trifles do not matter.
        for (said, real) in [("dark  MODE", "Dark mode"), ("WiFi", "Wi-Fi"), ("Wi-Fi", "WiFi 2")] {
            assert_eq!(result(said, role, named(real), role).0, "run", "{said} on {real}, {role}");
        }
        let other = json!({"label":"Appearance","names":["Dark mode"]});
        assert_eq!(result("Dark mode", role, other, role).0, "run", "any of its names");
        assert_eq!(result("WiFi", role, named("Wi-Max"), role).0, MOVED, "a part is not enough");
        // Without a name on either side, the kind decides, and the server hears what it was.
        for (said, real) in [("", "Dark mode"), ("Wi-Fi", "")] {
            assert_eq!(result(said, role, named(real), role), ("run".into(), json!({"label":real,"role":role})));
            assert_eq!(result(said, "button", named(real), role), (MOVED.into(), json!({"label":real,"role":role})));
        }
        assert_eq!(result("", "", named("Dark mode"), role).0, "run", "nothing was claimed");
    }
    // A button without a name may be called an image, or the other way round.
    assert_eq!(result("Settings", "button", named(""), "image").0, "run");
}

/// The screen moved, and something else is there now. That it is harmless by itself does not make it what was meant.
#[test]
fn no_click_lands_on_a_control_with_another_name() {
    let roles = [
        "button",
        "check box",
        "switch",
        "radio button",
        "menu item",
        "image",
        "group",
        "link",
        "row",
        "tab",
        "cell",
        "static text",
        "heading",
        "list item",
        "pop up button",
        "menu button",
        "menu bar item",
        "disclosure triangle",
        "slider",
        "close button",
        "text field",
        "text area",
        "search field",
        "combo box",
        "dock item",
        "hologram",
    ];
    let names = ["OK", "Shut Down", "Move to Trash", "Dark mode", "Bold", "Research"];
    for (role, name) in roles.iter().flat_map(|role| names.iter().map(move |name| (*role, *name))) {
        let seen = json!({"label":name,"role":role,"app":"Safari","secure":false});
        for kind in ["click", "double_click", "right_click"] {
            let is_field = role.contains("text ") || role.contains("field") || role.contains("combo");
            for meant in ["button", role] {
                if is_field && meant == role {
                    continue;
                }
                let action = json!({"kind":kind,"target":{"label":"Search","role":meant}});
                let effects = step(action, "", &seen).1;
                assert_eq!(outcome(&effects), MOVED, "{kind} on {role} {name}");
                assert_eq!(told(&effects)["label"], *name);
            }
        }
        assert_ne!(click(name, seen.clone()), MOVED, "its own name: {role} {name}");
        // Without a name on either side there is nothing to compare.
        let unnamed = step(json!({"target":{"label":"","role":role}}), "", &seen).1;
        assert_ne!(outcome(&unnamed), MOVED, "{role} {name}");
    }
    for role in roles.iter().filter(|role| !role.contains("text") && !role.contains("field")) {
        let nameless = json!({"label":"","role":role,"app":"Safari","secure":false});
        let effects = step(json!({"target":{"label":"Search","role":role}}), "", &nameless).1;
        assert_ne!(outcome(&effects), MOVED, "{role}");
    }
    // A page is not named after what is drawn on it.
    for role in ["web area", "canvas", "scroll area", "list"] {
        let page = json!({"label":"Untitled","role":role,"app":"Safari","secure":false});
        assert_eq!(click("Search", page), "run", "{role}");
    }
}

#[test]
fn trifles_do_not_stop_a_click() {
    for (said, real) in [
        ("dark  MODE", "Dark mode"),
        ("WiFi", "Wi-Fi"),
        ("Wi-Fi", "WiFi 2"),
        ("Inbox (12)", "Inbox"),
        ("Mom", "Mom, 12:04"),
        ("Subject", "Subject:"),
        ("Save", "Save ⌘S"),
        ("Save", "Save (Ctrl+S)"),
        ("Save ⇧⌘S", "Save"),
        ("E-mail", "Email"),
        ("Bold", "B old"),
    ] {
        for role in ["button", "switch", "row", "link"] {
            assert_eq!(click(said, json!({"label":real,"role":role,"app":"Safari"})), "run", "{said} on {real}");
        }
    }
    // Whole words are left over, or they stand in another order.
    for (said, real) in [
        ("WiFi", "Wi-Max"),
        ("Bold", "Bolder"),
        ("Old", "Bold"),
        ("Move to Notes", "Move to Trash"),
        ("Clear", "Clear History"),
        ("Clear History", "Clear"),
        ("Cancel", "Cancel Subscription"),
        ("Delete", "Do not delete this"),
        ("Mom", "Mom, See you on Sunday, 12:04"),
        ("Garden", "Garden - example.com"),
        ("Page 1", "Page 2"),
        ("to Save", "Save to"),
        ("Vote Option-A", "Vote Option-B"),
    ] {
        assert_eq!(click(said, json!({"label":real,"role":"button","app":"Safari"})), MOVED, "{said} on {real}");
    }
}

/// Some apps say with the name what the control holds now.
#[test]
fn what_a_control_holds_is_no_part_of_its_name() {
    let dark = json!({"label":"Dark mode, on","role":"switch","app":"Safari"});
    assert_eq!(click("Dark mode", merged(dark.clone(), &json!({"value":"on"}))), "run");
    assert_eq!(click("Dark mode", dark.clone()), MOVED);
    assert_eq!(click("Dark mode", merged(dark, &json!({"value":"off"}))), MOVED);
    let both = json!({"label":"Delete all, on","role":"switch","app":"Safari","value":"on"});
    assert_eq!(click("Delete", both), MOVED);
}

#[test]
fn signs_only_fit_the_same_signs() {
    let real = |label: &str, role: &str| json!({"label":label,"role":role,"app":"Safari"});
    for name in ["Shut Down", "Quit", "Clear History", "Multiply", "Add (or press +)", "Close tab ×"] {
        for sign in ["×", "+", "…", "⌘", "👍"] {
            assert_eq!(click(sign, real(name, "button")), MOVED, "{sign} on {name}");
        }
    }
    assert_eq!(click("+", real("×", "button")), MOVED);
    for sign in ["×", "+", "+/-"] {
        assert_eq!(click(sign, real(sign, "button")), "run", "{sign}");
        assert_eq!(click(sign, merged(real("Add", "button"), &json!({"names":[sign]}))), "run", "{sign}");
        assert_eq!(click(sign, real("", "image")), "run", "nothing to compare");
    }
    // The buttons of a window say by their kind what they are.
    for (sign, role) in [("×", "close button"), ("✕", "close button"), ("-", "minimize button"), ("+", "zoom button")]
    {
        assert_ne!(click(sign, real("Any words", role)), MOVED, "{sign} on {role}");
    }
    assert_eq!(click("+", real("Any words", "close button")), MOVED);
    // Signs say too little about what the button does. If the server says more, that decides, and it cannot be got round.
    assert_eq!(click("Delete", real("×", "button")), "ask");
}

/// The server only knows what the core told it, which may be the start of a long name.
#[test]
fn the_name_that_the_core_reports_always_fits() {
    let long =
        "Mom, See you on Sunday at the station, and please bring the tickets, the umbrella and the blue bag, 12:04";
    let names = [
        long.to_owned(),
        "a".repeat(200),
        "漢字".repeat(60),
        format!("{} ", "word, ".repeat(40)),
        format!("Don\u{2019}t {long}"),
        format!("❤\u{fe0f} Se\u{200b}arch\n {long}"),
        "Save as…".into(),
        "×".into(),
        "⌘S".into(),
        "Reload this page".into(),
    ];
    for (name, role) in names.iter().flat_map(|name| ["button", "row", "link", "switch"].map(|role| (name, role))) {
        let seen = json!({"label":name,"role":role,"app":"Safari"});
        let first = step(json!({}), "+", &seen).1;
        assert_eq!(outcome(&first), MOVED, "{role} {name}");
        let reported = told(&first)["label"].as_str().unwrap().to_owned();
        assert_ne!(click(&reported, seen.clone()), MOVED, "{reported} for {role} {name}");
        // A model may leave out the sign for what was cut off.
        if reported.chars().any(char::is_alphanumeric) {
            assert_ne!(click(reported.trim_end_matches('…'), seen), MOVED, "{reported} for {role} {name}");
        }
    }
    // Another long name with another start is another one.
    assert_eq!(click(long, json!({"label":format!("Dad, {long}"),"role":"row","app":"Safari"})), MOVED);
}
