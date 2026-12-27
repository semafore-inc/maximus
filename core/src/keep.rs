//! What a line of the lasting memory may look like. No list of words decides anything here: whether the person asked for it
//! is judged by the server from their words alone, and they see what was saved, with Undo.

use serde_json::Value;

use crate::text;

/// How many lines there can be.
pub(crate) const MOST: usize = 50;
const LONGEST: usize = 160;
/// Card numbers have 13 digits or more, and so do most account numbers.
const LONG_ROW: usize = 13;
/// A phone number with its country has at most so many.
const LONGEST_PHONE: usize = 15;

/// The line as it is saved and shown, or why it is none.
pub(crate) fn line(given: &Value) -> Result<String, &'static str> {
    let given = given.as_str().ok_or("unreadable")?.trim();
    if text::plain(given).trim().is_empty() || given.chars().any(is_unseen) {
        return Err("unreadable");
    }
    let line = given.split_whitespace().collect::<Vec<_>>().join(" ");
    if line.chars().count() > LONGEST {
        return Err("too_long");
    }
    if has_long_row(&line) { Err("digits") } else { Ok(line) }
}

/// The lines that the app gives, without any that is none. Nothing if it is no list, because memory is off then.
pub(crate) fn lines(given: &Value) -> Option<Vec<String>> {
    let all = given.as_array()?.iter().filter_map(|one| line(one).ok());
    Some(all.fold(Vec::new(), |known, one| {
        if known.len() >= MOST || is_known(&known, &one) { known } else { [known, vec![one]].concat() }
    }))
}

pub(crate) fn is_known(lines: &[String], line: &str) -> bool {
    let line = line.to_lowercase();
    lines.iter().any(|known| known.to_lowercase() == line)
}

/// What a person could not see in the line. Joiners and the marks behind an emoji belong to ordinary writing.
fn is_unseen(c: char) -> bool {
    let is_writing = matches!(c, '\u{200C}' | '\u{200D}' | '\u{FE0E}' | '\u{FE0F}' | '\t');
    !is_writing && (text::is_line_break(c) || text::plain(c.encode_utf8(&mut [0; 4])).is_empty())
}

/// Digits of any script count, also with spaces, dashes, dots and slashes between them.
fn has_long_row(line: &str) -> bool {
    let line = with_dashes(line);
    let is_row =
        |c: char| c.is_numeric() || c.is_whitespace() || matches!(c, '-' | '\u{2010}'..='\u{2015}' | '\u{2212}');
    line.split_inclusive(|c| !is_row(c))
        .scan(false, |after_plus, part| {
            let was_after_plus = std::mem::replace(after_plus, part.ends_with('+'));
            Some((was_after_plus, part.chars().filter(|c| c.is_numeric()).count()))
        })
        .any(|(is_phone, digits)| digits > if is_phone { LONGEST_PHONE } else { LONG_ROW.saturating_sub(1) })
}

/// A dot or a slash between two long groups of digits as a dash. In a date, at least one of the groups is short.
fn with_dashes(line: &str) -> String {
    let signs: Vec<char> = line.chars().collect();
    let is_long = |digits: usize| digits >= 3;
    let joins = |at: usize| {
        let (before, after) = signs.split_at(at);
        is_long(before.iter().rev().take_while(|c| c.is_numeric()).count())
            && is_long(after.iter().skip(1).take_while(|c| c.is_numeric()).count())
    };
    let shown = |(at, c): (usize, &char)| if matches!(c, '.' | '/') && joins(at) { '-' } else { *c };
    signs.iter().enumerate().map(shown).collect()
}
