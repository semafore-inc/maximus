//! Key combinations in one fixed form, so that what is judged is exactly what is pressed.

/// A key with its modifiers. `alt+cmd+S` and `["command", "option", "s"]` are the same chord.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Chord {
    /// Held keys, in a fixed order and without repeats.
    pub modifiers: Vec<&'static str>,
    /// The key that is pressed, such as `s`, `return` or `page_down`.
    pub key: String,
}

const MODIFIERS: [&str; 5] = ["cmd", "ctrl", "alt", "shift", "fn"];

fn modifier(name: &str) -> Option<&'static str> {
    Some(match name {
        "cmd" | "command" | "meta" | "super" | "win" | "⌘" => "cmd",
        "ctrl" | "control" | "⌃" => "ctrl",
        "alt" | "option" | "opt" | "⌥" => "alt",
        "shift" | "⇧" => "shift",
        "fn" | "function" => "fn",
        _ => return None,
    })
}

fn named_key(name: &str) -> Option<&'static str> {
    Some(match name {
        "return" | "enter" | "kp_enter" | "numpad_enter" | "keypad_enter" | "↩" | "⏎" | "⌤" => "return",
        "space" | "spacebar" | " " => "space",
        "tab" | "⇥" => "tab",
        "escape" | "esc" | "⎋" => "escape",
        "delete" | "backspace" | "⌫" => "delete",
        "forward_delete" | "del" | "⌦" => "forward_delete",
        "up" | "arrow_up" | "arrowup" | "↑" => "up",
        "down" | "arrow_down" | "arrowdown" | "↓" => "down",
        "left" | "arrow_left" | "arrowleft" | "←" => "left",
        "right" | "arrow_right" | "arrowright" | "→" => "right",
        "page_up" | "pageup" => "page_up",
        "page_down" | "pagedown" => "page_down",
        "home" => "home",
        "end" => "end",
        _ => return None,
    })
}

fn plain_key(name: &str) -> Option<String> {
    if let Some(named) = named_key(name) {
        return Some(named.to_owned());
    }
    let mut chars = name.chars();
    if let (Some(c), None) = (chars.next(), chars.next()) {
        return c.is_ascii_graphic().then(|| c.to_ascii_lowercase().to_string());
    }
    let number = name.strip_prefix('f')?.parse::<u8>().ok()?;
    (1..=20).contains(&number).then(|| format!("f{number}"))
}

impl Chord {
    /// Reads a key list. Exactly one key that is not a modifier is needed, and every name must be known.
    pub(crate) fn parse(names: &[&str]) -> Option<Self> {
        if names.is_empty() || names.len() > 6 {
            return None;
        }
        let lower: Vec<String> = names.iter().map(|n| n.to_lowercase()).collect();
        let held: Vec<&'static str> = lower.iter().filter_map(|n| modifier(n)).collect();
        let mut keys = lower.iter().filter(|n| modifier(n).is_none());
        let (Some(key), None) = (keys.next(), keys.next()) else {
            return None;
        };
        let modifiers = MODIFIERS.iter().copied().filter(|m| held.contains(m)).collect();
        Some(Self { modifiers, key: plain_key(key)? })
    }

    /// The names to press, modifiers first.
    pub(crate) fn names(&self) -> Vec<&str> {
        self.modifiers.iter().copied().chain([self.key.as_str()]).collect()
    }

    pub(crate) fn is(&self, modifiers: &[&str], key: &str) -> bool {
        self.key == key && self.modifiers == modifiers
    }

    /// The character this types when nothing but Shift is held.
    pub(crate) fn types_a_character(&self) -> bool {
        self.modifiers.iter().all(|m| *m == "shift") && (self.key.chars().count() == 1 || self.key == "space")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn different_spellings_become_one() {
        let expected = Chord::parse(&["cmd", "shift", "return"]);
        assert!(expected.is_some());
        for names in [["Shift", "Command", "Enter"], ["⇧", "⌘", "↩"], ["meta", "shift", "numpad_enter"]] {
            assert_eq!(Chord::parse(&names), expected);
        }
    }

    #[test]
    fn unclear_combinations_are_not_keys() {
        for names in [&[][..], &["cmd"], &["a", "b"], &["\n"], &["\r"], &["cmd", "launch"], &["f99"], &["é"]] {
            assert_eq!(Chord::parse(names), None, "{names:?}");
        }
    }
}
