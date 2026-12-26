//! Small text helpers for labels that come from other programs.

/// Characters that are invisible or reorder text, so what a person reads may differ from what is there.
fn is_hidden(c: char) -> bool {
    matches!(c,
        '\u{00AD}' | '\u{034F}' | '\u{061C}' | '\u{115F}' | '\u{1160}' | '\u{17B4}' | '\u{17B5}'
        | '\u{180B}'..='\u{180F}' | '\u{200B}'..='\u{200F}' | '\u{202A}'..='\u{202E}'
        | '\u{2060}'..='\u{206F}' | '\u{3164}' | '\u{FE00}'..='\u{FE0F}' | '\u{FEFF}' | '\u{FFA0}'
        | '\u{FFF0}'..='\u{FFFB}' | '\u{E0000}'..='\u{E0FFF}')
}

/// Letters that look like plain Latin ones but are not.
fn is_lookalike_block(c: char) -> bool {
    matches!(c,
        '\u{2100}'..='\u{214F}' | '\u{2460}'..='\u{24FF}' | '\u{FF01}'..='\u{FF5E}'
        | '\u{1D400}'..='\u{1D7FF}' | '\u{1F100}'..='\u{1F1FF}')
        // Common trade signs in labels are not a disguise.
        && !matches!(c, '\u{2116}' | '\u{2122}')
}

fn is_cyrillic_greek_or_similar(c: char) -> bool {
    matches!(c, '\u{0370}'..='\u{058F}' | '\u{13A0}'..='\u{13FF}' | '\u{1F00}'..='\u{1FFF}'
        | '\u{2C80}'..='\u{2CFF}' | '\u{A4D0}'..='\u{A4FF}' | '\u{AB70}'..='\u{ABBF}')
}

/// True for every character that ends a line somewhere.
pub(crate) fn is_line_break(c: char) -> bool {
    matches!(c, '\n' | '\r' | '\u{0B}' | '\u{0C}' | '\u{85}' | '\u{2028}' | '\u{2029}')
}

/// True when the text may read differently from what it is: hidden characters, look-alike letters or mixed scripts.
pub(crate) fn is_disguised(text: &str) -> bool {
    let hidden = |c: char| is_hidden(c) || is_lookalike_block(c) || (c.is_control() && !is_line_break(c));
    text.chars().any(hidden) || mixes_scripts(text)
}

/// Letters that look like others, words in mixed scripts, or marks that turn the order round. Marks that cannot be seen are
/// not enough, since ordinary names and emoji have them: judge the text without them as well.
pub(crate) fn is_misleading(text: &str) -> bool {
    let is_false_letter = |c: char| c.is_alphabetic() && is_lookalike_block(c) && c != '\u{2139}';
    text.chars().any(|c| is_false_letter(c) || matches!(c, '\u{202D}' | '\u{202E}')) || mixes_scripts(&plain(text))
}

fn mixes_scripts(text: &str) -> bool {
    text.split(|c: char| !c.is_alphanumeric())
        .any(|word| word.chars().any(|c| c.is_ascii_alphabetic()) && word.chars().any(is_cyrillic_greek_or_similar))
}

/// Lower-case words of a label. Apostrophes join, everything else that is not a letter or digit separates.
pub(crate) fn words(text: &str) -> Vec<String> {
    let joined: String = text.chars().filter(|c| !matches!(c, '\'' | '\u{2019}')).collect();
    joined.to_lowercase().split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()).map(str::to_owned).collect()
}

/// A role such as `AXTextField` or `text_field` as `text field`.
pub(crate) fn normal_role(role: &str) -> String {
    let bare = role.trim();
    let bare = bare.strip_prefix("AX").unwrap_or(bare);
    let spaced = bare.chars().fold((String::new(), false), |(mut out, was_lower), c| {
        if c.is_uppercase() && was_lower {
            out.push(' ');
        }
        out.push(c);
        (out, c.is_lowercase())
    });
    words(&spaced.0).join(" ")
}

/// The text with hidden and control characters written out, so an approval shows everything that is there.
pub(crate) fn visible(text: &str) -> String {
    text.chars().fold(String::with_capacity(text.len()), |mut out, c| {
        if c == '\n' {
            out.push('\n');
        } else if c.is_control() || is_hidden(c) || is_line_break(c) {
            out.push_str(&format!("\\u{{{:x}}}", u32::from(c)));
        } else {
            out.push(c);
        }
        out
    })
}

/// The text without what nobody can see. An approval shows such characters instead, see [`visible`].
pub(crate) fn plain(text: &str) -> String {
    text.chars().filter(|c| c.is_whitespace() || !(is_hidden(*c) || c.is_control())).collect()
}

/// The first `max` characters, for text that is shown but not approved.
pub(crate) fn shortened(text: &str, max: usize) -> String {
    let clean = visible(text);
    if clean.chars().count() <= max {
        return clean;
    }
    let mut out: String = clean.chars().take(max.saturating_sub(1)).collect();
    out.push('…');
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roles_from_different_sources_read_the_same() {
        for role in ["AXTextField", "text field", "text_field", " Text Field "] {
            assert_eq!(normal_role(role), "text field");
        }
        assert_eq!(normal_role("AXPopUpButton"), "pop up button");
    }

    #[test]
    fn disguises_are_noticed() {
        for text in ["S\u{200B}end", "S\u{0435}nd", "\u{FF33}\u{FF45}\u{FF4E}\u{FF44}", "\u{202E}dneS"] {
            assert!(is_disguised(text), "{text:?}");
        }
        for text in ["Send", "Отправить", "送信", "Été", "Don’t save"] {
            assert!(!is_disguised(text), "{text:?}");
        }
    }

    #[test]
    fn plain_text_has_only_what_can_be_seen() {
        assert_eq!(plain("Pass\u{AD}word\u{7}\tfor ❤\u{FE0F}\n"), "Password\tfor ❤\n");
    }

    #[test]
    fn hidden_characters_are_written_out() {
        assert_eq!(visible("a\u{202E}b\tc\nd"), "a\\u{202e}b\\u{9}c\nd");
    }
}
