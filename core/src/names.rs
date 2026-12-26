//! Whether what the server calls a control is one of the control's own names. It goes by facts, not by a list of words.

use crate::action::Target;
use crate::controls;
use crate::keys::Chord;
use crate::observed::Place;
use crate::text::{plain, words};

/// For a click: the name says the same as one of the control's own. `value` is what the control holds now, since some apps
/// say it with the name.
pub(crate) fn is_called(said: &str, place: &Place, value: Option<&str>) -> bool {
    let said = plain(said);
    // An empty description claims nothing.
    if said.trim().is_empty() || place.any_name(|name| is_as_told(&said, name)) {
        return true;
    }
    if words(&said).is_empty() {
        let (said, is_named) = (signs(&said), place.any_name(|name| !signs(name).is_empty()));
        return !is_named || place.any_name(|name| signs(name) == said) || is_the_sign_of(&place.role, &said);
    }
    // Signs alone are no name to compare words with. The click is then judged by what the server calls the control.
    if !place.any_name(|name| !words(name).is_empty()) {
        return true;
    }
    let value = value.map(words).unwrap_or_default();
    place.any_name(|name| is_the_same(&said, &plain(name), &value))
}

/// Both sides have words, or signs were meant and the control has a name.
pub(crate) fn can_be_compared(said: &str, place: &Place) -> bool {
    if words(said).is_empty() {
        !signs(said).is_empty() && place.any_name(|name| !signs(name).is_empty())
    } else {
        place.any_name(|name| !words(name).is_empty())
    }
}

/// For any other step: one of the control's own names agrees with the description. Either may say more than the other.
pub(crate) fn agree(hint: &Target, place: &Place) -> bool {
    let within = |a: &[String], b: &[String]| a.iter().all(|w| b.contains(w));
    // Signs alone are no name. A control that has nothing else is judged as unknown.
    let is_named = place.any_name(|name| !words(name).is_empty());
    let agree = |wanted: &str, real: &str| {
        let (wanted, real) = (words(wanted), words(real));
        // An empty description claims nothing.
        within(&wanted, &real) || (within(&real, &wanted) && !(real.is_empty() && is_named))
    };
    // A list of names leaves out what cannot be seen. A label that has such characters always asks before a click.
    place.any_name(|name| agree(&hint.label, name) || agree(&plain(&hint.label), &plain(name)))
}

/// The server only gets the start of a long name. If it repeats that, it means this one.
fn is_as_told(said: &str, name: &str) -> bool {
    let told = controls::short(name);
    said.trim() == told || (told.ends_with('…') && !words(&told).is_empty() && words(said) == words(&told))
}

fn signs(name: &str) -> String {
    plain(name).split_whitespace().collect()
}

/// The buttons of a window say what they are by their kind.
fn is_the_sign_of(role: &str, signs: &str) -> bool {
    let known: &[&str] = match role {
        "close button" => &["×", "✕", "✖", "⨯"],
        "minimize button" => &["-", "–", "−"],
        "zoom button" | "full screen button" => &["+"],
        _ => &[],
    };
    known.contains(&signs)
}

fn is_the_same(said: &str, name: &str, value: &[String]) -> bool {
    let is_one = |a: &str, b: &str| {
        let (a, b) = (words(a), words(b));
        holds(&a, &b, value) || holds(&b, &a, value)
    };
    // One side at a time, because two different shortcuts are two different controls.
    is_one(said, name) || is_one(&without_shortcut(said), name) || is_one(said, &without_shortcut(name))
}

/// All words of `a` follow each other in `b`, and may be split in another way, such as "WiFi" and "Wi-Fi 2". What is left
/// over in `b` says nothing else: only numbers, or what the control holds now.
fn holds(a: &[String], b: &[String], value: &[String]) -> bool {
    let whole = a.concat();
    let says_nothing = |before: &[String], after: &[String]| {
        let is_word = |word: &&String| !word.chars().all(char::is_numeric);
        let left: Vec<&String> = before.iter().chain(after).filter(is_word).collect();
        left.is_empty() || left == value.iter().filter(is_word).collect::<Vec<_>>()
    };
    let is_here = |start: usize| {
        let mut left = whole.as_str();
        for (end, word) in b.iter().enumerate().skip(start) {
            let Some(rest) = left.strip_prefix(word.as_str()) else { return false };
            left = rest;
            if left.is_empty() {
                let (before, after) = (b.get(..start), b.get(end.saturating_add(1)..));
                return says_nothing(before.unwrap_or_default(), after.unwrap_or_default());
            }
        }
        false
    };
    !whole.is_empty() && (0..b.len()).any(is_here)
}

/// The name without key combinations such as `⌘S`, `⇧ ⌘ S` or `(Ctrl+S)`.
fn without_shortcut(name: &str) -> String {
    let is_glyph = |c: char| matches!(c, '⌘' | '⌃' | '⌥' | '⇧');
    let mut left: Vec<&str> = Vec::new();
    let mut held = String::new();
    for part in name.split(|c: char| c.is_whitespace() || matches!(c, '(' | ')' | '[' | ']' | ',')) {
        if !part.is_empty() && part.chars().all(is_glyph) {
            held.push_str(part);
        } else if !part.is_empty() {
            if !is_chord(&format!("{held}{part}")) {
                left.push(part);
            }
            held.clear();
        }
    }
    left.join(" ")
}

/// Keys with one that is held.
fn is_chord(part: &str) -> bool {
    let glyphs = part.len().saturating_sub(part.trim_start_matches(['⌘', '⌃', '⌥', '⇧']).len());
    let (held, key) = part.split_at(glyphs);
    let held: Vec<String> = held.chars().map(String::from).collect();
    let names: Vec<&str> =
        held.iter().map(String::as_str).chain(key.split(['+', '-']).filter(|name| !name.is_empty())).collect();
    Chord::parse(&names).is_some_and(|chord| !chord.modifiers.is_empty())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn key_combinations_are_no_part_of_a_name() {
        for name in ["Save ⌘S", "Save (Ctrl+S)", "Save ⇧ ⌘ S", "Save [Command-S]", "⌥⌘S Save"] {
            assert_eq!(without_shortcut(name), "Save", "{name}");
        }
        for name in ["E-mail", "Alt-Text", "Plan B", "Shift work", "A+B", "Option"] {
            assert_eq!(without_shortcut(name), name);
        }
    }
}
