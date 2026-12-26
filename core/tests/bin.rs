//! Deleting something that lands in a bin runs. Deleting for good asks.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, has, merged};
use serde_json::{Value, json};

fn asks(action: Value, changed: &Value) -> bool {
    let mut app = App::working();
    app.act("a", action);
    let seen =
        json!({"label":"Delete","role":"menu item","app":"Notes","bundle":"com.apple.Notes","window":"All iCloud"});
    let effects = app.seen("a", "", merged(seen, changed));
    assert!(has(&effects, "perform") != has(&effects, "approval_show"), "{changed}: {effects:?}");
    has(&effects, "approval_show")
}

#[test]
fn what_lands_in_a_bin_runs() {
    for changed in [
        json!({}),
        json!({"label":"Delete Note"}),
        json!({"label":"Notiz löschen","app":"Notizen","window":"Alle Notizen"}),
        json!({"role":"button","names":["Delete the selected notes"], "label":"Delete"}),
        json!({"context":[{"name":"Text","value":"Milk"}]}),
        json!({"incomplete":true}),
    ] {
        assert!(!asks(json!({}), &changed), "{changed}");
    }
}

#[test]
fn what_is_gone_for_good_asks() {
    for changed in [
        json!({"window":"Recently Deleted"}),
        json!({"window":"Trash – iCloud"}),
        json!({"window":"Zuletzt gelöscht","app":"Notizen"}),
        json!({"window":"Notes"}),
        json!({"window":" "}),
        json!({"window":null}),
        json!({"label":"Delete Permanently"}),
        json!({"label":"Delete Folder"}),
        json!({"label":"Delete All"}),
        json!({"label":"Erase"}),
        json!({"names":["Delete immediately"]}),
        json!({"names":["Delete the selected folder"]}),
        json!({"names":["This cannot be undone"]}),
        json!({"names":[3]}),
        json!({"context":[{"name":"Text","value":"This note will be deleted. You can’t undo this action."}]}),
        json!({"context":[{"name":"Text","value":"It is deleted permanently."}]}),
        json!({"bundle":"com.example.other"}),
        json!({"app":"Safari","bundle":"com.apple.Safari"}),
        json!({"app":"Finder","bundle":"com.apple.finder"}),
        // How their windows are called is not known yet.
        json!({"app":"Mail","bundle":"com.apple.mail","window":"Inbox"}),
        json!({"app":"Photos","bundle":"com.apple.Photos","window":"Library"}),
        json!({"role":"link"}),
    ] {
        assert!(asks(json!({}), &changed), "{changed}");
    }
}

#[test]
fn the_delete_key_asks_only_in_the_bin() {
    let key = || json!({"kind":"key","keys":["delete"]});
    let row = json!({"label":"Lunch","role":"row","app":"Mail","bundle":"com.apple.mail","window":"Inbox"});
    assert!(!asks(key(), &row));
    assert!(asks(key(), &merged(row.clone(), &json!({"window":"Trash – iCloud"}))));
    // In a text it only erases letters.
    assert!(!asks(key(), &merged(row, &json!({"role":"text area","label":"","window":"Trash – iCloud"}))));
}
