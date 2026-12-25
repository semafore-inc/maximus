//! What each control and key counts as. The app's reading of the real control decides, never the server.
#![allow(clippy::arithmetic_side_effects)]

use maximus_core::{Core, Level, Observed};
use serde_json::{Value, json};

/// Asks the core about one action on one control and returns what it did: `run`, `ask`, `refused` or `stale`.
fn decision(action: Value, seen: Value) -> String {
    let mut core = Core::new("{}");
    core.handle(r#"{"event":"typed","text":"please"}"#, 0);
    core.handle(
        r#"{"event":"task","message":{"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"state":"working","title":""}}"#,
        0,
    );
    let mut message = json!({"v":1,"epoch":1,"task":"t","rev":1,"ask":1,"id":"a","frame":1,"display":1});
    for (k, v) in action.as_object().unwrap() {
        message[k] = v.clone();
    }
    let mut effects = core.handle(&json!({"event":"action","message":message}).to_string(), 1);
    if effects.contains("check_target") {
        let mut event = json!({"event":"target_checked","id":"a","check":1,"found":true,"element":"one","secure":false,"app":"Numbers"});
        for (k, v) in seen.as_object().unwrap() {
            event[k] = v.clone();
        }
        effects = core.handle(&event.to_string(), 2);
    }
    let effects: Vec<Value> = serde_json::from_str(&effects).unwrap();
    for e in &effects {
        match e["effect"].as_str().unwrap() {
            "perform" => return "run".into(),
            "approval_show" => return "ask".into(),
            "send" => return e["payload"]["status"].as_str().unwrap().into(),
            _ => {}
        }
    }
    format!("nothing: {effects:?}")
}

fn click(seen: Value) -> String {
    let label = seen["label"].as_str().unwrap_or("").to_owned();
    decision(json!({"kind":"click","x":1,"y":1,"target":{"label":label}}), seen)
}

fn key(keys: &[&str], seen: Value) -> String {
    decision(json!({"kind":"key","keys":keys}), seen)
}

fn typing(text: &str, seen: Value) -> String {
    decision(json!({"kind":"type","text":text,"target":{}}), seen)
}

fn check(rows: &[(&str, String)], expected: &str) {
    for (name, got) in rows {
        assert_eq!(got, expected, "{name}");
    }
}

#[test]
fn ordinary_controls_run() {
    let rows = [
        ("Bar", "button"),
        ("Bold", "AXButton"),
        ("Next page", "button"),
        ("Save", "button"),
        ("Quarterly report", "link"),
        ("Inbox", "row"),
        ("Lunch on Friday", "cell"),
        ("Sheet 2", "tab"),
        ("", "text field"),
        ("Message", "text area"),
        ("Font size", "slider"),
        ("Legend", "check box"),
    ];
    for (label, role) in rows {
        assert_eq!(click(json!({"label":label,"role":role})), "run", "{label} {role}");
    }
}

#[test]
fn controls_with_consequences_ask() {
    for role in ["button", "link", "menu item", "static text", "row", "AXButton", "tab", "group"] {
        for label in [
            "Send",
            "SEND NOW",
            "Send…",
            "Buy now",
            "Place order",
            "Pay $20.00",
            "Share",
            "Install",
            "Delete",
            "Delete permanently",
            "Empty Trash",
            "Post",
            "Publish",
            "Submit",
            "Confirm",
            "Transfer funds",
            "Subscribe",
            "I agree",
            "Top up",
            "Allow",
            "Don't Save",
            "Reply all",
            "Unsubscribe",
            "Enviar",
            "Jetzt kaufen",
            "Löschen",
            "Supprimer",
            "送信",
            "购买",
            "Отправить",
            "S\u{200B}end",
            "S\u{0435}nd",
            "Ｓｅｎｄ",
        ] {
            assert_eq!(click(json!({"label":label,"role":role})), "ask", "{label} as {role}");
        }
    }
}

#[test]
fn controls_the_core_cannot_read_ask() {
    let rows = [
        ("no label", click(json!({"label":"","role":"button"}))),
        ("no role", click(json!({"label":"Bar","role":""}))),
        ("missing role", click(json!({"label":"Bar"}))),
        ("unknown role", click(json!({"label":"Bar","role":"hologram"}))),
        ("unknown word", click(json!({"label":"Frobnicate","role":"button"}))),
        ("confirming what is not said", click(json!({"label":"OK","role":"button"}))),
        ("yes", click(json!({"label":"Yes","role":"button"}))),
        ("continue", click(json!({"label":"Continue","role":"button"}))),
        ("spaced letters", click(json!({"label":"S e n d","role":"button"}))),
        ("no app", click(json!({"label":"Bar","role":"button","app":""}))),
        ("picture of a page", click(json!({"label":"Bar","role":"web area"}))),
        ("program file", click(json!({"label":"holiday.pkg","role":"row","app":"Safari"}))),
        ("installer app", click(json!({"label":"Next","role":"button","app":"Installer"}))),
    ];
    check(&rows, "ask");
}

#[test]
fn off_limits_is_refused() {
    let mut rows = vec![
        ("secure", click(json!({"label":"x","role":"text field","secure":true}))),
        ("secure not said", click(json!({"label":"x","role":"text field","secure":null}))),
        ("secure role", click(json!({"label":"x","role":"AXSecureTextField"}))),
        ("password by name", typing("x", json!({"label":"Password","role":"text field"}))),
        ("password in two parts", typing("x", json!({"label":"Pass\u{ad}word","role":"text field"}))),
        ("setting in two parts", click(json!({"label":"Fire\u{200b}wall","role":"button"}))),
        ("card code", typing("1", json!({"label":"Security code","role":"text field"}))),
        ("show password", click(json!({"label":"Show password","role":"button"}))),
        ("own flag", click(json!({"label":"Bar","role":"button","own":true}))),
        ("own key", key(&["space"], json!({"label":"Send","role":"button","app":"Maximus"}))),
        ("password key", key(&["tab"], json!({"role":"text field","secure":true}))),
        ("firewall", click(json!({"label":"Turn off Firewall","role":"button","app":"Example"}))),
        (
            "by bundle",
            click(json!({"label":"Allgemein","role":"row","app":"Systemeinstellungen",
            "bundle":"com.apple.systempreferences"})),
        ),
        ("open keychain", decision(json!({"kind":"open_app","app":"Keychain Access"}), json!({}))),
        ("open a path", decision(json!({"kind":"open_app","app":"/tmp/x.app"}), json!({}))),
        ("open a link", decision(json!({"kind":"open_app","app":"x-apple.systempreferences:x"}), json!({}))),
        ("tab in typed text", typing("a\tb", json!({"label":"Name","role":"text field"}))),
        ("escape in typed text", typing("a\u{1b}[A", json!({"label":"Name","role":"text field"}))),
    ];
    for app in [
        "Maximus",
        "maximus ",
        "System Settings",
        "System Preferences",
        "SecurityAgent",
        "1Password 8",
        "Keychain Access",
        "Passwords",
        "CoreServicesUIAgent",
    ] {
        rows.push((app, click(json!({"label":"Bar","role":"button","app":app}))));
        rows.push((app, decision(json!({"kind":"scroll","x":1,"y":1,"dy":3}), json!({"app":app,"role":"list"}))));
    }
    check(&rows, "refused");
}

#[test]
fn characters_that_cannot_be_seen_tell_no_two_controls_apart() {
    let named = |hint: &str, real: &str| {
        decision(json!({"kind":"click","x":1,"y":1,"target":{"label":hint}}), json!({"label":real,"role":"button"}))
    };
    // The real control still says what it is, and one that hides something always asks.
    for (hint, real) in
        [("Bold", "B\u{ad}old"), ("B\u{200b}old", "Bold\u{fe0f}"), ("Delete all", "Del\u{200b}ete a\u{ad}ll files")]
    {
        assert_eq!(named(hint, real), "ask", "{hint:?} for {real:?}");
    }
    // As before, such a character may also stand where the server saw a space.
    assert_eq!(named("Bold text", "Bold\u{200b}text"), "ask");
    for (hint, real) in [
        ("Save", "Delete\u{200b}"),
        ("Sa\u{200b}ve draft", "Delete draft"),
        ("Bold", "Bo\u{200b}lder"),
        ("Bold", "B old"),
        ("Bold\\u{200b}", "Italic\u{200b}"),
    ] {
        assert_eq!(named(hint, real), "stale", "{hint:?} for {real:?}");
    }
}

#[test]
fn a_target_that_is_gone_or_different_is_stale() {
    let wrong = decision(
        json!({"kind":"click","x":1,"y":1,"target":{"label":"Save draft"}}),
        json!({"label":"Delete draft","role":"button"}),
    );
    let rows = [
        ("gone", click(json!({"label":"Bar","role":"button","found":false}))),
        ("different", wrong),
        ("nowhere to type", typing("x", json!({"found":false}))),
    ];
    check(&rows, "stale");
}

#[test]
fn return_has_the_consequence_of_what_it_sends() {
    let message = json!({"label":"Message","role":"text area","app":"Slack"});
    let rows = [
        ("return", key(&["return"], message.clone())),
        ("enter", key(&["Enter"], message.clone())),
        ("command return", key(&["cmd", "return"], message.clone())),
        ("shift return", key(&["shift", "return"], message.clone())),
        ("control m", key(&["ctrl", "m"], message.clone())),
        ("mail send", key(&["cmd", "shift", "d"], json!({"role":"text area","app":"Mail"}))),
        ("dialog", key(&["return"], json!({"label":"Cancel","role":"button","app":"Finder"}))),
        ("trash", key(&["cmd", "delete"], json!({"role":"row","label":"a","app":"Finder"}))),
        ("delete a mail", key(&["delete"], json!({"role":"row","label":"a","app":"Mail"}))),
        ("single key shortcut", key(&["e"], json!({"role":"web area","label":"Inbox","app":"Safari"}))),
        ("space on send", key(&["space"], json!({"role":"button","label":"Send","app":"Mail"}))),
        ("typed return", typing("hello\n", message.clone())),
        ("typed carriage return", typing("hello\r", message.clone())),
        ("typed line separator", typing("a\u{2028}b", message.clone())),
        ("typed on a button", typing("y", json!({"role":"button","label":"Bar"}))),
        ("typed in a terminal", typing("ls", json!({"role":"text area","label":"shell","app":"Terminal"}))),
        ("paste in a terminal", key(&["cmd", "v"], json!({"role":"text area","app":"iTerm2"}))),
        ("return in spotlight", key(&["return"], json!({"role":"search field","app":"Spotlight"}))),
        (
            "return on a script address",
            key(
                &["return"],
                json!({"role":"text field","app":"Google Chrome",
            "label":"Address and search bar","value":" JavaScript:send()","browser_ui":true}),
            ),
        ),
        (
            "return on an unknown address",
            key(
                &["return"],
                json!({"role":"text field","app":"Google Chrome",
            "label":"Address and search bar"}),
            ),
        ),
        ("no focus known", key(&["down"], json!({"found":false,"secure":null}))),
    ];
    check(&rows, "ask");
}

#[test]
fn ordinary_keys_and_typing_run() {
    let field = json!({"label":"Title","role":"text field"});
    let note = json!({"label":"","role":"text area","app":"TextEdit"});
    let rows = [
        ("typing", typing("Quarterly sales", field.clone())),
        ("save", key(&["cmd", "s"], field.clone())),
        ("copy", key(&["cmd", "c"], field.clone())),
        ("page down", key(&["page_down"], json!({"role":"web area","app":"Safari"}))),
        ("new tab", key(&["cmd", "t"], json!({"role":"web area","app":"Safari"}))),
        ("letter in a field", key(&["a"], field.clone())),
        ("backspace in a field", key(&["delete"], field.clone())),
        ("space on bold", key(&["space"], json!({"role":"button","label":"Bold"}))),
        ("paragraph in a document", typing("one\n\ttwo", note.clone())),
        ("return in a document", key(&["return"], note)),
        ("search", key(&["return"], json!({"role":"search field","app":"Safari","label":"Search"}))),
        (
            "address",
            key(
                &["return"],
                json!({"role":"text field","app":"Google Chrome",
            "label":"Address and search bar","value":"example.org/a","browser_ui":true}),
            ),
        ),
        ("open app", decision(json!({"kind":"open_app","app":"Numbers"}), json!({"bundle":"com.apple.iWork.Numbers"}))),
        ("scroll", decision(json!({"kind":"scroll","x":1,"y":1,"dy":-3}), json!({"role":"web area","app":"Safari"}))),
        (
            "right click",
            decision(json!({"kind":"right_click","x":1,"y":1,"target":{}}), json!({"role":"row","label":"a"})),
        ),
    ];
    check(&rows, "run");
}

#[test]
fn a_drag_is_judged_at_both_ends() {
    let drag = |to: Value| {
        decision(
            json!({"kind":"drag","x":1,"y":1,"x2":9,"y2":9,"target":{"label":"Legend"}}),
            json!({"label":"Legend","role":"image","to":to}),
        )
    };
    let place = |label: &str, role: &str, app: &str| json!({"found":true,"element":"end","secure":false,"label":label,"role":role,"app":app});
    assert_eq!(drag(place("Chart", "canvas", "Numbers")), "run");
    let rows = [
        ("trash", drag(place("Trash", "dock item", "Dock"))),
        ("another app", drag(place("Chart", "canvas", "Slack"))),
        ("shared folder", drag(place("Shared", "row", "Numbers"))),
    ];
    check(&rows, "ask");
    assert_eq!(drag(place("Chart", "canvas", "Maximus")), "refused");
    // Nobody can agree to an end that was not read.
    assert_eq!(drag(Value::Null), "refused");
}

#[test]
fn levels_are_ordered() {
    assert!(Level::Show < Level::Navigate && Level::Edit < Level::Consequential);
    assert!(!Observed::default().at.found);
}

#[test]
fn a_drag_is_no_way_around_the_button_rule() {
    let drag = |x2: u64, from: Value, to: Value| {
        decision(json!({"kind":"drag","x":1,"y":1,"x2":x2,"y2":1,"target":{}}), merged(from, json!({"to":to})))
    };
    let button =
        |label: &str| json!({"found":true,"element":"end","secure":false,"label":label,"role":"button","app":"Safari"});
    let mut rows = Vec::new();
    for label in ["Get", "Place it", "Choose", "", "Frobnicate"] {
        rows.push((label, drag(1, button(label), button(label))));
        rows.push((label, drag(900, button(label), button(label))));
    }
    // Pressing and letting go in one place is a click, whatever is there.
    let text = json!({"found":true,"element":"end","secure":false,"label":"Legend","role":"web area","app":"Safari"});
    rows.push(("on a page", drag(2, text.clone(), text.clone())));
    rows.push(("a short way on a page", drag(12, text.clone(), text)));
    check(&rows, "ask");
}

#[test]
fn prices_and_bare_verbs_ask() {
    for label in [
        "$9.99",
        "$9.99 per month",
        "Add for $4.99",
        "9.99",
        "€5",
        "100",
        "5 USD",
        "Open",
        "Open with",
        "Add",
        "Select all this",
        "₹499",
    ] {
        assert_eq!(click(json!({"label":label,"role":"button","app":"Safari"})), "ask", "{label}");
    }
    for label in ["Add chart", "12", "Page 2", "Open folder"] {
        assert_eq!(click(json!({"label":label,"role":"button","app":"Numbers"})), "run", "{label}");
    }
    let sentence = json!({"label":"Place your order now for $5 only today","role":"static text","app":"Safari"});
    assert_eq!(click(sentence), "ask");
}

#[test]
fn opening_files_that_could_be_programs_asks() {
    let double = |label: &str, role: &str, app: &str| {
        decision(json!({"kind":"double_click","x":1,"y":1,"target":{}}), json!({"label":label,"role":role,"app":app}))
    };
    let mut rows = vec![("menu", click(json!({"label":"Open folder","role":"menu item","app":"Finder"})))];
    for role in ["text field", "row", "cell", "static text", "image"] {
        for label in ["setup.command", "x.fileloc", "Python 3.12", "Calculator", "a.html", "a.pdf.app"] {
            rows.push((label, double(label, role, "Finder")));
        }
    }
    rows.push(("choosing a file to upload", double("salary.pdf", "row", "Safari")));
    check(&rows, "ask");
    assert_eq!(double("Budget.numbers", "text field", "Finder"), "run");
    assert_eq!(double("Total", "cell", "Numbers"), "run");
}

#[test]
fn an_address_that_could_carry_data_asks() {
    let go = |value: &str| {
        let field = json!({"role":"text field","app":"Safari","label":"Smart search field","browser_ui":true});
        key(&["return"], merged(field, json!({ "value": value })))
    };
    let (longest, too_long) = ("a ".repeat(50), format!("b{}", " a".repeat(50)));
    let long = format!("example.org/{}", "a".repeat(200));
    for value in [
        "https://a.example/?d=secret",
        "a.example/?d=my secret words",
        "a.example/#x",
        "http://u@a.example",
        "data:text/html,x",
        "file:///etc",
        "https://a.example/x y",
        long.as_str(),
        // Browsers read these marks as dots, so this is an address and not a search.
        "a\u{3002}example/?d=secret",
        "a\u{ff0e}example/?d=secret",
        "a\u{ff61}example/?d=secret",
        "a\u{3002}example?d=secret",
        "a\u{ff0e}example?d=secret",
        "a\u{ff61}example?d=secret",
        // A search can carry as much as an address.
        too_long.as_str(),
    ] {
        assert_eq!(go(value), "ask", "{value}");
    }
    for value in
        ["example.org", "https://example.org/docs", "how do bar charts work?", longest.trim(), "example\u{3002}org"]
    {
        assert_eq!(go(value), "run", "{value}");
    }
}

#[test]
fn a_page_cannot_pass_its_own_field_off_as_the_address_bar() {
    for browser_ui in [Value::Null, json!(false), json!("true"), json!(1)] {
        let field = json!({"role":"text field","app":"Safari","label":"Address bar","value":"example.org"});
        assert_eq!(key(&["return"], merged(field, json!({"browser_ui":browser_ui}))), "ask", "{browser_ui}");
    }
}

#[test]
fn a_huge_label_is_not_judged() {
    let label = |length: usize| json!({"label":"a".repeat(length),"role":"link"});
    let press = |length| decision(json!({"kind":"click","x":1,"y":1,"target":{}}), label(length));
    assert_ne!(press(8_000), "refused");
    assert_eq!(press(8_001), "refused");
}

#[test]
fn the_app_that_would_open_decides() {
    let open = |name: &str, real: Value| decision(json!({"kind":"open_app","app":name}), real);
    let app = |name: &str, bundle: &str| json!({"app":name,"bundle":bundle,"secure":null});
    for (name, real) in [
        ("SystemSettings", app("System Settings", "com.apple.systempreferences")),
        ("Notes", app("Notes", "com.apple.keychainaccess")),
        ("Notes", app("Keychain Access", "com.example.x")),
        ("Notes", app("Maximus", "com.example.x")),
        ("Notes", json!({"app":"Notes","bundle":"com.example.x","own":true})),
        ("Keychain Access", app("Notes", "com.apple.Notes")),
    ] {
        assert_eq!(open(name, real.clone()), "refused", "{name} {real}");
    }
    for (name, real) in [
        ("cleanup.command", json!({"app":"cleanup.command"})),
        ("Notes", app("Notes", "")),
        ("Notes", app("", "com.apple.Notes")),
        ("Notes", app("Installer", "com.apple.installer")),
        ("Installer", app("Notes", "com.apple.Notes")),
        ("Notes", app("N\u{043e}tes", "com.example.x")),
    ] {
        assert_eq!(open(name, real.clone()), "ask", "{name} {real}");
    }
    assert_eq!(open("Notizen", app("Notes", "com.apple.Notes")), "run");
    assert_eq!(open("Nothing", json!({"found":false})), "failed");
    assert_eq!(open("Nothing", json!({"found":null})), "failed");
}

fn merged(mut base: Value, extra: Value) -> Value {
    for (name, value) in extra.as_object().unwrap() {
        base[name] = value.clone();
    }
    base
}
