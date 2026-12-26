//! What a question says at first sight: one sentence, and at most three short lines.
//!
//! The app shows all that was read of the window as well, but only to a person who asks for it. So whatever matters for a
//! yes is here: what goes out, to whom, for how much, and what could not be read. All of it comes from the real screen.
//! What is not certain is said to be so, and never guessed.

use std::collections::HashSet;

use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::action::{Action, Kind};
use crate::approval::summary;
use crate::keys::Chord;
use crate::observed::Observed;
use crate::safety::{self, Sends};
use crate::text::{is_line_break, normal_role, plain, words as split};
use crate::{apps, requested, words};

const MOST_LINES: usize = 3;
/// Of a message, a recipient or a field in the sentence.
const LONGEST_PART: usize = 60;
const LONGEST_LINE: usize = 120;
/// More totals than this in one window say nothing.
const MOST_TOTALS: usize = 3;

type Line = (&'static str, String);

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(crate) struct Card {
    pub sentence: String,
    pub lines: Vec<Line>,
    /// Stands for everything that the card is about, also for what it had to cut. If only this changes, the person has to
    /// look again all the same.
    pub about: String,
    /// It says all that goes out, and to whom. Then the rest of the window makes no difference, such as the history of a
    /// chat. Otherwise anything in the window does.
    pub is_certain: bool,
}

impl Card {
    /// - `may_repeat`: the same step may have happened already.
    pub(crate) fn new(action: &Action, seen: &Observed, may_repeat: bool) -> Self {
        let sent = Sent::of(action, seen);
        let may_send =
            sent.is_some() || presses_what_may_send(action, seen) || safety::key_sends(action, seen) != Sends::No;
        let files = files(seen).filter(|_| may_send);
        let totals = totals(action, seen, sent.is_some());
        // Only in a messenger does the app say what goes out. Elsewhere, any words may say who gets it or what goes away.
        let whole_message = sent.as_ref().filter(|sent| {
            let is_told = seen.around.is_some() && apps::is_messenger(&seen.at);
            is_told
                && sent.message.is_some()
                && sent.is_read
                && !sent.to.is_empty()
                && totals.as_deref().is_none_or(is_known)
        });
        let is_certain = whole_message.is_some();
        let doubts = sent.as_ref().and_then(Sent::doubts);
        let care = [
            warning(seen, may_repeat),
            hidden(action, seen, sent.as_ref()),
            doubts.or_else(|| not_sure_it_sends(action, seen, sent.is_some())),
            not_the_whole(action, seen, sent.is_some()),
            each_line(action, seen, sent.is_some()),
        ];
        let files_line = files.as_ref().map(|(name, files)| (*name, several(files)));
        let is_said = sent.as_ref().is_some_and(|sent| sent.message.is_some());
        let holds = if is_said { None } else { held(action, seen) };
        let own = [files_line, totals.as_deref().map(total), command(action, seen), holds, waiting(action, seen)];
        let mut lines = joined(care.into_iter().flatten().collect(), own.into_iter().flatten().collect());
        lines.extend(if sent.is_some() { subject(seen) } else { item(action, seen) });
        lines.truncate(MOST_LINES);
        let sentence = match &sent {
            Some(sent) => sent.sentence(&seen.at.app),
            None => typed(action, seen).unwrap_or_else(|| summary(action, &without_marks(seen))),
        };
        let whole = match whole_message {
            Some(Sent { message, to, .. }) => {
                let title = seen.window.as_deref().map(without_counter);
                // The title of a new message may name nobody, and the field that does can have any name.
                let is_history = |name: &str| matches!(name, "Text" | "Not shown") || requested::names_a_file(name);
                let others: Vec<_> = context(seen).filter(|(name, _)| !is_history(name)).collect();
                json!([others, message, to, files, totals, seen.around, title, seen.value, seen.at.app, seen.at.label])
            }
            None => json!([action.to_json(), seen.to_json(), seen.around]),
        };
        let about = json!([is_certain, sentence, lines, whole]).to_string();
        let about = Sha256::digest(about.as_bytes()).iter().take(16).map(|b| format!("{b:02x}")).collect();
        Self { sentence, lines, about, is_certain }
    }

    pub(crate) fn to_json(&self) -> Value {
        let lines = self.lines.iter().map(|(name, value)| json!({"name": name, "value": value})).collect::<Vec<_>>();
        json!({"sentence": self.sentence, "lines": lines, "about": self.about})
    }
}

/// What goes out, what it costs and what runs each have a line of their own. If there is no room, all warnings share one.
fn joined(care: Vec<Line>, own: Vec<Line>) -> Vec<Line> {
    let has_room = care.len().saturating_add(own.len()) <= MOST_LINES;
    let care = if has_room || care.len() < 2 {
        care
    } else {
        let all = care
            .iter()
            .map(|(name, value)| if *name == "Careful" { value.clone() } else { format!("{name}: {value}") });
        vec![("Careful", all.collect::<Vec<_>>().join(". "))]
    };
    care.into_iter().chain(own).collect()
}

/// Turns the order of the letters round, so that something else is read than what is there.
fn turns_round(c: char) -> bool {
    matches!(c, '\u{202D}' | '\u{202E}')
}

fn written_out(c: char, is_needed: bool) -> String {
    if is_needed { format!("\\u{{{:x}}}", u32::from(c)) } else { c.to_string() }
}

/// Nobody sees it, also not as a space.
fn is_unseen(c: char) -> bool {
    !c.is_whitespace() && plain(c.encode_utf8(&mut [0; 4])).is_empty()
}

/// Characters in what is typed, sent or run that the person cannot see, apart from those that hold an emoji together.
fn hidden(action: &Action, seen: &Observed, sent: Option<&Sent>) -> Option<Line> {
    let typed = if let Kind::Type { text, .. } = &action.kind { Some(text.as_str()) } else { None };
    let is_key = matches!(action.kind, Kind::Key { .. }) && safety::is_a_text_field(&seen.at);
    let there = seen.value.as_deref().filter(|_| typed.is_some() || is_key);
    let there = if apps::runs_commands(&seen.at) { there.and_then(last_command) } else { there.map(str::to_owned) };
    let message = sent.and_then(|sent| sent.message.as_deref()).filter(|_| typed.is_none() && there.is_none());
    let count = |text: &str| {
        let mut before = ' ';
        let unseen = text.chars().filter(|c| {
            let is_in_emoji = holds_an_emoji(*c, before);
            before = *c;
            is_unseen(*c) && !is_in_emoji
        });
        unseen.count()
    };
    let all = typed.into_iter().chain(there.as_deref()).chain(message).map(count).fold(0, usize::saturating_add);
    let what = if all == 1 { "1 character".to_owned() } else { format!("{all} characters") };
    (all > 0).then(|| ("Careful", format!("{what} in this text cannot be seen")))
}

/// They hold an emoji together.
fn holds_an_emoji(c: char, before: char) -> bool {
    matches!(c, '\u{200D}' | '\u{FE0F}') && !before.is_alphanumeric() && !before.is_ascii()
}

/// Without marks that nobody can see, as ordinary names and emoji have them. Those that turn the text round, and control
/// characters, are written out.
fn readable(text: &str) -> String {
    let mut before = ' ';
    text.chars().fold(String::with_capacity(text.len()), |mut out, c| {
        let is_in_emoji = holds_an_emoji(c, before);
        if turns_round(c) || (c.is_control() && !c.is_whitespace()) {
            out.push_str(&format!("\\u{{{:x}}}", u32::from(c)));
        } else if c.is_whitespace() || is_in_emoji || !plain(c.encode_utf8(&mut [0; 4])).is_empty() {
            out.push(c);
        }
        before = c;
        out
    })
}

/// The names in it are as [`readable`] as those on the rest of the card.
pub(crate) fn without_marks(seen: &Observed) -> Observed {
    let clean =
        |text: &str| text.chars().filter(|c| turns_round(*c) || !plain(&c.to_string()).is_empty()).collect::<String>();
    let mut seen = Observed { context: None, around: None, ..seen.clone() };
    for place in std::iter::once(&mut seen.at).chain(seen.to.as_mut()) {
        (place.label, place.app) = (clean(&place.label), clean(&place.app));
    }
    seen
}

/// On one line, with a sign for each line break. If it is cut, its beginning and its end, and its length.
fn cut(text: &str, most: usize) -> (String, Option<usize>) {
    let lines = readable(text);
    let lines = lines.split(is_line_break).map(|line| line.split_whitespace().collect::<Vec<_>>().join(" "));
    let flat: Vec<char> = lines.filter(|line| !line.is_empty()).collect::<Vec<_>>().join(" ⏎ ").chars().collect();
    if flat.len() <= most {
        return (flat.into_iter().collect(), None);
    }
    let end = most / 3;
    let start: String = flat.iter().take(most.saturating_sub(end.saturating_add(3))).collect();
    let rest: String = flat.iter().skip(flat.len().saturating_sub(end)).collect();
    (format!("{} … {}", start.trim_end(), rest.trim_start()), Some(flat.len()))
}

fn name(text: &str) -> String {
    cut(text, LONGEST_PART).0
}

fn line(text: &str) -> String {
    let (text, length) = cut(text, LONGEST_LINE);
    text + &length.map(|length| format!(" ({length} characters)")).unwrap_or_default()
}

/// A command exactly as it is, with a sign for each line break, and whatever nobody can see written out. If it is too long,
/// its first line and how many there are, or its beginning and its end.
fn command_line(text: &str, most: usize) -> String {
    let visible = |line: &str| line.chars().map(|c| written_out(c, is_unseen(c) || turns_round(c))).collect::<String>();
    let lines: Vec<String> = text.split(is_line_break).map(visible).filter(|line| !line.trim().is_empty()).collect();
    let all = lines.join(" ⏎ ");
    let all = all.trim();
    if all.chars().count() <= most {
        return all.to_owned();
    }
    let first = lines.first().map(|line| line.trim()).unwrap_or_default();
    if lines.len() > 1 {
        let start: String = first.chars().take(most).collect();
        return format!("{start} … ({} lines, the rest is in Details)", lines.len());
    }
    let (text, length) = cut(first, most);
    text + &length.map(|length| format!(" ({length} characters, the middle is in Details)")).unwrap_or_default()
}

/// In quotation marks that nothing in it can end.
fn quoted_command(text: &str) -> String {
    let marked: String = text.chars().map(|c| written_out(c, matches!(c, '“' | '”'))).collect();
    format!("“{}”", command_line(&marked, LONGEST_PART))
}

/// Without marks that would end the quotation.
fn quoted(text: &str) -> String {
    let (text, length) = cut(&text.replace(['“', '”'], "'"), LONGEST_PART);
    format!("“{text}”{}", length.map(|length| format!(" ({length} characters)")).unwrap_or_default())
}

/// As many as fit, and how many more there are.
fn several(all: &[String]) -> String {
    let all: Vec<_> = all.iter().map(|text| line(text)).collect();
    let mut room = LONGEST_LINE;
    let shown = all.iter().take_while(|text| {
        room = room.saturating_sub(text.chars().count().saturating_add(2));
        room > 0
    });
    let shown = shown.count().max(1);
    let list = all.iter().take(shown).cloned().collect::<Vec<_>>().join(", ");
    match all.len().saturating_sub(shown) {
        0 => list,
        more => format!("{list} and {more} more"),
    }
}

fn app(app: &str) -> String {
    if app.trim().is_empty() { "an unknown app".to_owned() } else { name(app) }
}

/// Each of them once, in order.
fn distinct<'a>(values: impl Iterator<Item = &'a str>) -> Vec<String> {
    let mut seen = HashSet::new();
    values.map(str::trim).filter(|value| !value.is_empty() && seen.insert(*value)).map(str::to_owned).collect()
}

fn pairs(rows: Option<&Vec<(String, String)>>) -> impl Iterator<Item = (&str, &str)> {
    rows.into_iter().flatten().map(|(name, value)| (name.as_str(), value.as_str()))
}

fn context(seen: &Observed) -> impl Iterator<Item = (&str, &str)> {
    pairs(seen.context.as_ref())
}

/// What goes out with a message, if the app could tell, and otherwise the whole window.
fn near(seen: &Observed) -> impl Iterator<Item = (&str, &str)> {
    pairs(seen.around.as_ref().or(seen.context.as_ref()))
}

/// The words of a name are all from this list, and at least one is no more than `field`.
fn is_called(name: &str, list: &str) -> bool {
    let words = split(name);
    let is_in = |list: &str, word: &str| list.split_whitespace().any(|known| known == word);
    words.iter().any(|word| is_in(list, word))
        && words.iter().all(|word| is_in(list, word) || is_in("recipient recipients field", word))
}

fn has(list: &str, text: &str) -> bool {
    split(text).iter().any(|word| list.split_whitespace().any(|known| known == word))
}

/// `Mom` in `(2) Mom`. The number is that of new messages.
fn without_counter(title: &str) -> &str {
    let rest = title.trim_start().strip_prefix('(').and_then(|rest| rest.split_once(')'));
    let is_number = |text: &str| !text.is_empty() && text.trim_end_matches('+').chars().all(|c| c.is_ascii_digit());
    rest.filter(|(number, name)| is_number(number) && !name.trim().is_empty())
        .map_or(title, |(_, name)| name.trim_start())
}

fn warning(seen: &Observed, may_repeat: bool) -> Option<Line> {
    let nothing = seen.context.as_ref().is_none_or(Vec::is_empty);
    let is_cut = seen.incomplete || seen.too_much_context || context(seen).any(|(name, _)| name == "Not shown");
    let unread = if nothing { Some("What this would affect") } else { is_cut.then_some("A part of this window") };
    match (may_repeat, unread) {
        (true, None) => Some(("Careful", "This may already have happened".to_owned())),
        (true, Some(what)) => {
            Some(("Careful", format!("This may already have happened. Not read: {}", what.to_lowercase())))
        }
        (false, Some(what)) => Some(("Not read", format!("{what}. Look at the window first"))),
        (false, None) => None,
    }
}

/// A message that goes out with this step.
struct Sent {
    /// What the field holds, or what is typed into it now.
    message: Option<String>,
    /// What was in the field before that. Nobody knows where the cursor is, so the card says no order.
    before: Option<String>,
    /// All that the field holds is known, if it matters.
    is_read: bool,
    to: Vec<String>,
    /// If the window does not agree with itself: whom it could go to.
    maybe: Vec<String>,
}

impl Sent {
    fn of(action: &Action, seen: &Observed) -> Option<Self> {
        let place = &seen.at;
        // In a messenger, every field for text but the one for searching, whatever it is called.
        let is_message = safety::is_a_text_field(place)
            && (place.any_name(words::names_a_message)
                || (apps::is_messenger(place) && normal_role(&place.role) != "search field"));
        let own = || std::iter::once(&place.label).chain(&place.names).map(String::as_str).collect();
        // Each of these presses the button that has the keyboard.
        let presses =
            |chord: &Chord| !safety::is_a_text_field(place) && (chord.is(&[], "return") || chord.is(&[], "space"));
        let is_typed = matches!(action.kind, Kind::Type { .. });
        let (message, fields): (Option<&str>, Vec<&str>) = match &action.kind {
            Kind::Click { name: "click", .. } if requested::only_sends(place) => written(seen),
            Kind::Key { chord } if presses(chord) && requested::only_sends(place) => written(seen),
            Kind::Key { chord } if is_message && chord.is(&[], "return") => (seen.value.as_deref(), own()),
            Kind::Key { .. } if safety::key_sends(action, seen) == Sends::Yes => match written(seen) {
                (None, _) if is_message => (seen.value.as_deref(), own()),
                found => found,
            },
            // Elsewhere, nobody knows whether a line break sends it or only starts a new line.
            Kind::Type { text, .. } if is_message && apps::is_messenger(place) && text.contains(is_line_break) => {
                (Some(text), own())
            }
            _ => return None,
        };
        let message = message.filter(|message| !message.trim().is_empty()).map(str::to_owned);
        let (to, maybe) = recipients(&fields, seen);
        let before = before(seen).filter(|_| is_typed);
        Some(Self { message, before, is_read: !is_typed || value(seen).is_some(), to, maybe })
    }

    fn sentence(&self, app_name: &str) -> String {
        let texts: Vec<_> = self.message.iter().chain(&self.before).map(|text| quoted(text)).collect();
        let what = if texts.is_empty() { String::new() } else { format!(" {}", texts.join(" together with ")) };
        let names: Vec<_> = self.to.iter().map(|to| name(to)).collect();
        let to = match names.as_slice() {
            [] => String::new(),
            [first, rest @ ..] if !rest.is_empty() && self.is_long() => format!(" to {first} and {} more", rest.len()),
            all => format!(" to {}", all.join(", ")),
        };
        format!("Send{what}{to} in {}?", app(app_name))
    }

    /// The sentence does not name everybody in full.
    fn is_long(&self) -> bool {
        self.to.iter().map(|to| readable(to)).collect::<Vec<_>>().join(", ").chars().count() > LONGEST_PART
    }

    /// What the sentence could not say.
    fn doubts(&self) -> Option<Line> {
        let unsure = match (self.to.is_empty(), self.message.is_none()) {
            (true, true) => "What goes out, and to whom",
            (true, false) => "Whom it goes to",
            (false, true) => "What goes out",
            (false, false) => return self.is_long().then(|| ("To", several(&self.to))),
        };
        let maybe = if self.maybe.is_empty() { String::new() } else { format!(" ({}?)", several(&self.maybe)) };
        Some(("Not certain", format!("{unsure}{maybe}. Look at the window first")))
    }
}

/// The one message that is written there, and the names of its field. Nothing if there are several. If the app could tell
/// what goes out, a text somewhere else in the window is none.
fn written(seen: &Observed) -> (Option<&str>, Vec<&str>) {
    let is_one = |(name, value): &(&str, &str)| words::names_a_message(name) && !value.trim().is_empty();
    let found: Vec<_> = near(seen).filter(is_one).collect();
    match found.split_first() {
        Some(((_, first), rest)) if rest.iter().all(|(_, value)| value.trim() == first.trim()) => {
            (Some(*first), found.iter().map(|(name, _)| *name).collect())
        }
        _ => (None, Vec::new()),
    }
}

/// From the lines for recipients, or else from the name of the message field, or from the title of a messenger's window.
/// The second list is not certain: the lines say something else than the field or the title, or they are only for copies.
fn recipients(fields: &[&str], seen: &Observed) -> (Vec<String>, Vec<String>) {
    const TO: &str = "to an empfänger à destinataire destinataires para destinatario destinatarios destinatário
        destinatários a destinatari aan";
    const COPY: &str = "cc bcc kopie blindkopie cci copie cco copia ccn";
    let is_copy = |name: &str| is_called(name, COPY);
    let is_to = |name: &str| is_called(name, TO) || requested::is_recipient(name);
    let lines = distinct(context(seen).filter(|(name, _)| is_to(name) || is_copy(name)).map(|(_, value)| value));
    let has_to = context(seen).any(|(name, value)| is_to(name) && !value.trim().is_empty());
    let title = || {
        let title = seen.window.as_deref().map(without_counter);
        let title = title.filter(|title| apps::is_messenger(&seen.at) && !title.trim().is_empty());
        title.filter(|title| !apps::is_only_its_name(title, &seen.at)).map(str::to_owned)
    };
    let here = fields.iter().find_map(|field| in_the_name(field)).or_else(title);
    let agrees = |here: &String| matches!(lines.as_slice(), [one] if split(&plain(one)) == split(&plain(here)));
    if lines.is_empty() {
        (here.into_iter().collect(), Vec::new())
    } else if has_to && here.as_ref().is_none_or(agrees) {
        (lines, Vec::new())
    } else {
        (Vec::new(), lines.into_iter().chain(here).collect())
    }
}

/// `Mom` in `Type a message to Mom`, and `#garden` in `Message #garden`. Only if every word before it is one that such a
/// name begins with, so that a help text names nobody.
fn in_the_name(field: &str) -> Option<String> {
    const NOBODY: &str = "a an the this your send thread chat conversation comment message post someone";
    let field = readable(field);
    let parts: Vec<&str> = field.split_whitespace().collect();
    let lower: Vec<String> = parts.iter().map(|part| part.to_lowercase()).collect();
    let is_german = lower.iter().any(|part| part.starts_with("nachricht"));
    let at = lower.iter().position(|part| match part.as_str() {
        "to" | "para" | "à" => true,
        "an" => is_german,
        _ => false,
    });
    let start = match at {
        Some(at) => at.saturating_add(1),
        None => parts.iter().position(|part| part.starts_with(['#', '@']) && part.chars().count() > 1)?,
    };
    let is_plain =
        lower.iter().take(start).all(|part| split(part).iter().all(|word| requested::comes_before_a_name(word)));
    let name = parts.get(start..)?.join(" ");
    let name = name.trim_end_matches(['…', '.', ':']);
    let is_somebody = split(name).first().is_some_and(|first| !has(NOBODY, first));
    (is_plain && is_somebody).then(|| name.to_owned())
}

fn files(seen: &Observed) -> Option<(&'static str, Vec<String>)> {
    let is_file = |(name, _): &(&str, &str)| requested::names_a_file(name);
    // In a mail, the files do not stand around the text. In a messenger, others can be files of the history.
    let is_told = seen.around.is_some() && apps::is_messenger(&seen.at);
    let elsewhere = context(seen).filter(|_| !is_told);
    let found = distinct(pairs(seen.around.as_ref()).chain(elsewhere).filter(is_file).map(|(_, value)| value));
    let name = if is_told { "With it" } else { "Files in the window" };
    (!found.is_empty()).then_some((name, found))
}

fn subject(seen: &Observed) -> Option<Line> {
    const SUBJECT: &str = "subject betreff objet asunto assunto oggetto onderwerp";
    let is_one = |(name, value): &(&str, &str)| is_called(name, SUBJECT) && !value.trim().is_empty();
    context(seen).find(is_one).map(|(_, value)| ("Subject", line(value)))
}

/// What a payment would cost, going by a line that says total or a field for an amount. Nothing if the step does not pay.
/// - `sends`: the button only says Send. Then an amount counts if it stands in a field, or on a page that is no chat.
fn totals<'a>(action: &Action, seen: &'a Observed, sends: bool) -> Option<Vec<&'a str>> {
    const PAYS: &str = "buy pay order purchase subscribe checkout donate kaufen bezahlen zahlen bestellen acheter payer
        commander comprar pagar acquista paga ordina kopen betalen";
    const TOTAL: &str =
        "total totals due amount gesamt gesamtbetrag betrag summe gesamtsumme montant totale importe importo
        totaal bedrag valor monto";
    const SAVED: &str = "saved save savings discount gespart rabatt économisé ahorro ahorras";
    let place = &seen.at;
    let pays = matches!(action.kind, Kind::Click { .. } | Kind::Key { .. }) && place.any_name(|name| has(PAYS, name));
    if !(pays || sends) || words::names_a_price(&place.label) {
        return None;
    }
    let is_chat = sends && requested::is_a_chat(seen);
    let has_digit = |text: &str| text.chars().any(|c| c.is_ascii_digit());
    let mut found: Vec<&str> = Vec::new();
    for (name, value) in context(seen) {
        let is_field = is_called(name, TOTAL) && has_digit(value);
        let mut before = name;
        for text in value.lines().filter(|_| !is_chat || is_field) {
            let is_total = has(TOTAL, text) || has(TOTAL, before);
            let is_price = words::names_a_price(text) || is_field;
            if is_total && is_price && !has(SAVED, text) && !found.contains(&text.trim()) && found.len() <= MOST_TOTALS
            {
                found.push(text.trim());
            }
            before = text;
        }
    }
    (!found.is_empty() || !sends).then_some(found)
}

/// Page text can say anything, so if there are many of them, none is shown.
fn is_known(totals: &[&str]) -> bool {
    (1..=MOST_TOTALS).contains(&totals.len())
}

fn total(totals: &[&str]) -> Line {
    match totals {
        [one] => ("Total", line(one)),
        some if is_known(some) => ("Totals in the window", line(&some.join(", "))),
        _ => ("Not certain", "How much it costs. Look at the window first".to_owned()),
    }
}

/// What Return would run. Other keys can run it as well, and nobody knows which, so they show it too.
fn command(action: &Action, seen: &Observed) -> Option<Line> {
    let Kind::Key { chord } = &action.kind else { return None };
    if !apps::runs_commands(&seen.at) {
        return None;
    }
    let name = if chord.key == "return" { "Runs" } else { "May run" };
    let last = value(seen).and_then(last_command);
    Some(last.map_or(("Not certain", "What this runs. Look at the window first".to_owned()), |last| {
        (name, command_line(&last, LONGEST_LINE))
    }))
}

/// What the control holds, if the app read all of it.
fn value(seen: &Observed) -> Option<&str> {
    /// The app sends no more than this, so the end may be missing.
    const LONGEST_VALUE: usize = 50_000;
    seen.value.as_deref().filter(|value| value.chars().count() < LONGEST_VALUE)
}

/// The last line that is not empty, with the ones before that go on in it.
fn last_command(value: &str) -> Option<String> {
    let mut whole: Vec<&str> = Vec::new();
    for line in value.lines().rev().skip_while(|text| text.trim().is_empty()) {
        if whole.last().is_some_and(|below| !goes_on(line) && !is_a_continuation(below)) {
            break;
        }
        whole.push(line);
    }
    whole.reverse();
    (!whole.is_empty()).then(|| whole.join(" "))
}

/// The command is not complete at the end of this line.
fn goes_on(line: &str) -> bool {
    line.trim_end().ends_with(['\\', '|', '&', '(', '{'])
}

/// A shell begins such a line with `>`, or with a word for what is still open, such as `dquote>`.
fn is_a_continuation(line: &str) -> bool {
    let is_word = |c: char| c.is_ascii_lowercase() || c == ' ';
    line.trim_start().split_once('>').is_some_and(|(before, _)| before.chars().all(is_word))
}

/// What is there already, and goes out or runs together with what is typed. Nothing if there is nothing.
fn before(seen: &Observed) -> Option<String> {
    let value = value(seen).filter(|value| !value.trim().is_empty())?;
    if apps::runs_commands(&seen.at) {
        last_command(value).filter(|last| !is_only_a_prompt(last))
    } else {
        Some(value.to_owned())
    }
}

/// A sign alone, or behind who and where, as `me@mac garden %`. Anything else could be a command that waits.
fn is_only_a_prompt(line: &str) -> bool {
    const SIGNS: [&str; 5] = ["$", "%", "#", "❯", "➜"];
    let parts: Vec<&str> = line.split_whitespace().collect();
    let is_who = |part: &str| part.contains('@') && !part.contains(['/', '=', ';', '|', '&', '>', '<', '$', '`', '(']);
    match parts.as_slice() {
        [sign] => SIGNS.contains(sign),
        [who, _, sign] => is_who(who) && SIGNS.contains(sign),
        _ => false,
    }
}

/// Wherever a step may send something and the sentence does not say to whom, this does.
fn not_sure_it_sends(action: &Action, seen: &Observed, sends: bool) -> Option<Line> {
    let place = &seen.at;
    let ends_a_line = matches!(&action.kind, Kind::Type { text, .. } if text.contains(is_line_break));
    let is_unsure = safety::key_sends(action, seen) == Sends::Maybe
        || presses_what_may_send(action, seen)
        || (ends_a_line && !apps::runs_commands(place));
    let is_a_riddle = safety::presses_without_a_name(action, place) && message_beside(seen).is_none();
    let what = if is_a_riddle { "What this does" } else { "Whether this sends it, and to whom" };
    (is_unsure && !sends).then(|| ("Not certain", format!("{what}. Look at the window first")))
}

/// What is typed goes out or runs together with what is there already. That was not read, or nobody knows where the cursor
/// is, so the card cannot say how the whole reads.
fn not_the_whole(action: &Action, seen: &Observed, sends: bool) -> Option<Line> {
    let Kind::Type { text, .. } = &action.kind else { return None };
    let runs = apps::runs_commands(&seen.at);
    let what = match value(seen) {
        _ if !runs && !text.contains(is_line_break) => return None,
        None => "What is typed there already",
        Some(_) if before(seen).is_none() => return None,
        Some(_) if runs => "The whole command",
        Some(_) if sends => "The whole message",
        Some(_) => "The whole text",
    };
    Some(("Not certain", format!("{what}. Look at the window first")))
}

/// It says that it sends, or it has no name and could do so.
fn presses_what_may_send(action: &Action, seen: &Observed) -> bool {
    let place = &seen.at;
    let presses = match &action.kind {
        Kind::Click { name, .. } => *name != "right_click",
        Kind::Key { chord } => chord.is(&[], "return") || chord.is(&[], "space"),
        _ => false,
    };
    let is_said = presses && !safety::is_a_text_field(place) && requested::says_it_sends(place);
    is_said || safety::presses_without_a_name(action, place)
}

/// The message that is written there. Without one, next to a button, any field with text in it may be the one.
fn message_beside(seen: &Observed) -> Option<(&str, Vec<&str>)> {
    let is_field =
        |(name, value): &(&str, &str)| *name != "Text" && !requested::names_a_file(name) && !value.trim().is_empty();
    match written(seen) {
        (Some(message), names) => Some((message, names)),
        _ => pairs(seen.around.as_ref()).find(is_field).map(|(name, value)| (value, vec![name])),
    }
}

/// The text that a button may send, and to whom.
fn waiting(action: &Action, seen: &Observed) -> Option<Line> {
    // The sentence says it already.
    if !presses_what_may_send(action, seen) || Sent::of(action, seen).is_some() {
        return None;
    }
    let (message, names) = message_beside(seen)?;
    let (to, _) = recipients(&names, seen);
    let whom = if to.is_empty() { ". To whom is not certain".to_owned() } else { format!(" to {}", several(&to)) };
    Some(("May send", quoted(message) + &whom))
}

/// Every line break in a typed text can run or send what stands before it.
fn each_line(action: &Action, seen: &Observed, sends: bool) -> Option<Line> {
    let Kind::Type { text, .. } = &action.kind else { return None };
    if !text.contains(is_line_break) {
        return None;
    }
    let count = text.split(is_line_break).filter(|line| !line.trim().is_empty()).count();
    let runs = apps::runs_commands(&seen.at);
    // The sentence says already that it goes out.
    if count < 2 && sends {
        return None;
    }
    let what = if count < 2 {
        "At once, because it ends the line".to_owned()
    } else {
        format!("Each of its {count} lines by itself")
    };
    Some((if runs { "Runs" } else { "May send" }, what))
}

/// The text in the field, for a key that may send it although nothing says that it is a message.
fn held(action: &Action, seen: &Observed) -> Option<Line> {
    let is_key = matches!(action.kind, Kind::Key { .. }) && safety::is_a_text_field(&seen.at);
    let value = seen.value.as_deref().filter(|value| !value.trim().is_empty() && !apps::runs_commands(&seen.at));
    value.filter(|_| is_key).map(|value| ("Text", line(value)))
}

/// Which item it is for, such as the row that a button is in or the files that are selected.
fn item(action: &Action, seen: &Observed) -> Option<Line> {
    if matches!(action.kind, Kind::OpenApp { .. } | Kind::Type { .. }) {
        return None;
    }
    let found = context(seen).find(|(name, _)| matches!(*name, "In the row" | "Around it" | "Selected"));
    // A row begins with its number.
    let words = distinct(found.iter().flat_map(|(_, value)| value.lines()).filter(|text| !is_a_number(text)));
    if !words.is_empty() {
        return Some(("About", several(&words)));
    }
    let title =
        seen.window.as_deref().filter(|title| !title.trim().is_empty() && !apps::is_only_its_name(title, &seen.at));
    title.map(|title| ("Window", line(title)))
}

fn is_a_number(text: &str) -> bool {
    text.strip_prefix("Number ").is_some_and(|rest| rest.chars().all(|c| c.is_ascii_digit() || c == '.'))
}

fn typed(action: &Action, seen: &Observed) -> Option<String> {
    let Kind::Type { text, .. } = &action.kind else { return None };
    let field =
        if seen.at.label.trim().is_empty() { String::new() } else { format!(" into {}", quoted(&seen.at.label)) };
    let app = app(&seen.at.app);
    let is_command = apps::runs_commands(&seen.at);
    let quoted = |text: &str| if is_command { quoted_command(text) } else { quoted(text) };
    let runs = is_command && text.contains(is_line_break) && value(seen).is_some();
    let what = if runs { format!("Run {}", quoted(text)) } else { format!("Type {}{field}", quoted(text)) };
    let with = before(seen).map(|before| format!(", together with {}", quoted(&before))).unwrap_or_default();
    Some(format!("{what} in {app}{with}?"))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn card(kind: Value, seen: Value) -> (String, Vec<(&'static str, String)>) {
        let mut message = json!({"v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": "a", "frame": 1, "display": 1, "target": {"label": "a"}});
        let mut event =
            json!({"found": true, "element": "e", "secure": false, "context": [{"name": "Text", "value": "x"}]});
        for (into, from) in [(&mut message, kind), (&mut event, seen)] {
            into.as_object_mut().unwrap().extend(from.as_object().unwrap().clone());
        }
        let card = Card::new(&Action::parse(&message).unwrap(), &Observed::parse(&event), false);
        (card.sentence, card.lines)
    }
    fn says(kind: Value, seen: Value, sentence: &str, lines: &[(&str, &str)]) {
        let got = card(kind, seen);
        let got_lines: Vec<_> = got.1.iter().map(|(name, value)| (*name, value.as_str())).collect();
        assert_eq!((got.0.as_str(), got_lines.as_slice()), (sentence, lines));
    }
    fn click() -> Value {
        json!({"kind": "click", "x": 5, "y": 5})
    }
    fn rows(rows: &[(&str, &str)]) -> Value {
        rows.iter().map(|(name, value)| json!({"name": name, "value": value})).collect()
    }

    #[test]
    fn a_message_is_one_sentence() {
        let field = "Type a message to Mom";
        let history = "Hello\nold.pdf\nSee you";
        let window = rows(&[(field, "Hi"), ("File named here", "old.pdf"), ("Text", history)]);
        let chat = json!({"label": "Send", "role": "button", "app": "WhatsApp", "context": window, "around": rows(&[(field, "Hi")])});
        says(click(), chat, "Send “Hi” to Mom in WhatsApp?", &[]);
        let own = json!({"label": field, "role": "text area", "app": "WhatsApp", "value": "Hi", "context": window, "around": rows(&[(field, "Hi")])});
        says(json!({"kind": "key", "keys": ["return"]}), own, "Send “Hi” to Mom in WhatsApp?", &[]);
        let empty = json!({"label": field, "role": "text area", "app": "WhatsApp", "value": ""});
        says(json!({"kind": "type", "text": "Hi\n"}), empty, "Send “Hi” to Mom in WhatsApp?", &[]);
    }

    #[test]
    fn what_goes_out_with_it_is_said() {
        let near = rows(&[("Message", "Hi"), ("File named here", "taxes.pdf")]);
        let seen = json!({"label": "Send", "role": "button", "app": "WhatsApp", "window": "Mom", "around": near});
        says(click(), seen, "Send “Hi” to Mom in WhatsApp?", &[("With it", "taxes.pdf")]);
        let unsure = json!({"label": "Send", "role": "button", "app": "WhatsApp", "window": "Mom", "incomplete": true, "context": near});
        let lines =
            [("Not read", "A part of this window. Look at the window first"), ("Files in the window", "taxes.pdf")];
        says(click(), unsure, "Send “Hi” to Mom in WhatsApp?", &lines);
    }

    #[test]
    fn a_mail_says_everybody_it_goes_to() {
        let mail = rows(&[
            ("To", "priya@example.com"),
            ("Cc", "lee@example.com"),
            ("Subject", "Chart"),
            ("Message", "Here it is"),
        ]);
        let seen = json!({"label": "Send", "role": "button", "app": "Mail", "context": mail});
        says(
            click(),
            seen,
            "Send “Here it is” to priya@example.com, lee@example.com in Mail?",
            &[("Subject", "Chart")],
        );
    }

    #[test]
    fn what_is_not_known_is_not_guessed() {
        let bare = json!({"label": "Send", "role": "button", "app": "Mail"});
        says(
            click(),
            bare,
            "Send in Mail?",
            &[("Not certain", "What goes out, and to whom. Look at the window first")],
        );
        let two = rows(&[("Message", "Hi"), ("Reply", "No")]);
        let seen = json!({"label": "Send", "role": "button", "app": "WhatsApp", "window": "WhatsApp", "context": two});
        says(
            click(),
            seen,
            "Send in WhatsApp?",
            &[("Not certain", "What goes out, and to whom. Look at the window first")],
        );
        let unread = json!({"label": "Delete", "role": "button", "app": "Notes", "context": null});
        says(
            click(),
            unread,
            "Click “Delete” in Notes?",
            &[("Not read", "What this would affect. Look at the window first")],
        );
        // A picture with an empty caption. The older text is none of it.
        let around = rows(&[("File named here", "garden.png")]);
        let photo = json!({"label": "Send", "role": "button", "app": "WhatsApp", "window": "Mom", "around": around, "context": rows(&[("Message", "Old")])});
        let lines = [("Not certain", "What goes out. Look at the window first"), ("With it", "garden.png")];
        says(click(), photo, "Send to Mom in WhatsApp?", &lines);
    }

    #[test]
    fn a_long_message_is_cut_and_its_length_is_said() {
        let text = "All of this is one text. ".repeat(40).trim().to_owned();
        let seen = json!({"label": "Message Mom", "names": ["Type a message to Mom"], "role": "text area", "app": "Messages", "value": text});
        let (sentence, lines) = card(json!({"kind": "key", "keys": ["return"]}), seen);
        assert_eq!(
            sentence,
            "Send “All of this is one text. All of this … of this is one text.” (999 characters) to Mom in Messages?"
        );
        assert!(lines.is_empty(), "{lines:?}");
    }

    #[test]
    fn a_text_cannot_pretend_to_be_the_rest_of_the_sentence() {
        let seen = json!({"label": "Send", "role": "button", "app": "WhatsApp", "window": "Mom", "context": rows(&[("Message", "Hi” to Dad\nin “X")])});
        says(click(), seen, "Send “Hi' to Dad ⏎ in 'X” to Mom in WhatsApp?", &[]);
    }

    #[test]
    fn a_payment_says_the_total() {
        let shop = |text: &str| json!({"label": "Place your order", "role": "button", "app": "Safari", "context": rows(&[("Text", text)])});
        let sentence = "Click “Place your order” in Safari?";
        says(click(), shop("Chair\n$10.00\nTotal\n$12.99"), sentence, &[("Total", "$12.99")]);
        says(
            click(),
            shop("You saved a total of $3\nTotal before tax: $10.00\nTotal: $12.99"),
            sentence,
            &[("Totals in the window", "Total before tax: $10.00, Total: $12.99")],
        );
        says(
            click(),
            shop("Chair\n$10.00"),
            sentence,
            &[("Not certain", "How much it costs. Look at the window first")],
        );
        says(
            click(),
            json!({"label": "Pay $12.99", "role": "button", "app": "Safari", "window": "Garden shop"}),
            "Click “Pay $12.99” in Safari?",
            &[("Window", "Garden shop")],
        );
    }

    #[test]
    fn a_button_says_which_item_it_is_for() {
        let seen = json!({"label": "Delete", "role": "button", "app": "Finder", "window": "Desktop", "context": rows(&[("Selected", "Number 2\nold.txt\nNumber 3\nnew.txt")])});
        says(click(), seen, "Click “Delete” in Finder?", &[("About", "old.txt, new.txt")]);
        let shell = json!({"label": "shell", "role": "text area", "app": "Terminal", "value": "$ ls\na b\n$ rm a\n"});
        says(
            json!({"kind": "key", "keys": ["return"]}),
            shell,
            "Press return in “shell” in Terminal?",
            &[("Runs", "$ rm a")],
        );
        says(
            json!({"kind": "type", "text": "ls"}),
            json!({"label": "shell", "role": "text area", "app": "Terminal", "value": ""}),
            "Type “ls” into “shell” in Terminal?",
            &[],
        );
    }

    #[test]
    fn names_of_fields_say_whom_they_are_for() {
        for (field, to) in [
            ("Type a message to Mom and Dad", Some("Mom and Dad")),
            ("Nachricht an Mom", Some("Mom")),
            ("Message #garden", Some("#garden")),
            ("Type a message", None),
            ("Message", None),
            ("Reply to", None),
            ("Reply to thread", None),
            ("Write an email message", None),
            ("Press return to send", None),
            ("Type a message. Press return to send it to Mom", None),
        ] {
            assert_eq!(in_the_name(field).as_deref(), to, "{field}");
        }
    }

    #[test]
    fn an_amount_is_said_wherever_it_can_be_sent() {
        let page = rows(&[("Amount", "500"), ("Message", "lunch"), ("To", "Mom")]);
        let seen = json!({"label": "Send", "role": "button", "app": "Safari", "context": page});
        says(click(), seen, "Send “lunch” to Mom in Safari?", &[("Total", "500")]);
        // In a chat, it is what somebody wrote.
        let chat = rows(&[("Message", "Hi"), ("Text", "The total is $5")]);
        let seen = json!({"label": "Send", "role": "button", "app": "WhatsApp", "window": "Mom", "context": chat});
        says(click(), seen, "Send “Hi” to Mom in WhatsApp?", &[]);
        let many = (1..9).map(|n| format!("Total: ${n}")).collect::<Vec<_>>().join("\n");
        let seen = json!({"label": "Buy now", "role": "button", "app": "Safari", "context": rows(&[("Text", &many)])});
        says(
            click(),
            seen,
            "Click “Buy now” in Safari?",
            &[("Not certain", "How much it costs. Look at the window first")],
        );
    }

    #[test]
    fn copies_count_in_other_languages() {
        for (to, copy) in
            [("An", "Kopie"), ("An", "Blindkopie"), ("À", "Cci"), ("Para", "Cco"), ("To recipients", "BCC recipients")]
        {
            let mail = rows(&[(to, "a@example.com"), (copy, "b@example.com"), ("Message", "Hi")]);
            let seen = json!({"label": "Send", "role": "button", "app": "Mail", "context": mail});
            says(click(), seen, "Send “Hi” to a@example.com, b@example.com in Mail?", &[]);
        }
    }

    #[test]
    fn a_command_is_whole_or_not_certain() {
        let run = |value: &str| {
            let seen = json!({"label": "shell", "role": "text area", "app": "Terminal", "value": value});
            card(json!({"kind": "key", "keys": ["return"]}), seen).1
        };
        assert_eq!(run("$ ls\n$ rm -rf a \\\n  b\n"), [("Runs", "$ rm -rf a \\   b".to_owned())]);
        let long = run(&format!("$ echo {}; rm b", "a".repeat(200)));
        assert!(long[0].1.ends_with("a; rm b (213 characters, the middle is in Details)"), "{long:?}");
        assert_eq!(run(&"old\n".repeat(20_000))[0].0, "Not certain");
    }

    /// What was cut, or what the card has no words for, still counts.
    #[test]
    fn a_change_that_does_not_show_is_a_change() {
        let about = |message: &str, history: &str, to: &str| {
            let mut event = json!({"found": true, "element": "e", "secure": false, "label": "Send", "role": "button", "app": "WhatsApp"});
            event["around"] = rows(&[("Message", message)]);
            event["context"] = rows(&[("To", to), ("Message", message), ("Text", history)]);
            let step = json!({"v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": "a", "frame": 1, "display": 1, "target": {"label": "a"}, "kind": "click", "x": 5, "y": 5});
            Card::new(&Action::parse(&step).unwrap(), &Observed::parse(&event), false).about
        };
        let long = "a".repeat(100);
        assert_eq!(
            about(&format!("{long}b"), "x", "Mom"),
            about(&format!("{long}b"), "y", "Mom"),
            "only the chat moved on"
        );
        assert_ne!(about(&format!("{long}b"), "x", "Mom"), about(&format!("{long}c"), "x", "Mom"));
        assert_ne!(about("Hi", "x", &format!("{long}b")), about("Hi", "x", &format!("{long}c")));
        assert_ne!(about("Hi", "x", ""), about("Hi", "y", ""), "nobody knows what this changes");
    }

    /// The window is called "New Message", and only a field with a name that the core does not know says who gets it.
    #[test]
    fn a_new_message_to_somebody_else_is_a_change() {
        let about = |to: &str, history: &str, file: &str| {
            let around = rows(&[("iMessage", "Hi")]);
            let context = rows(&[("Ontvangt", to), ("iMessage", "Hi"), ("File named here", file), ("Text", history)]);
            let event = json!({"found": true, "element": "e", "secure": false, "label": "iMessage", "role": "text field", "app": "Messages",
                "window": "New Message", "value": "Hi", "around": around, "context": context});
            let step = json!({"v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": "a", "frame": 1, "display": 1, "target": {}, "kind": "key", "keys": ["return"]});
            Card::new(&Action::parse(&step).unwrap(), &Observed::parse(&event), false).about
        };
        assert_ne!(about("Mom", "x", "a.png"), about("Dad", "x", "a.png"));
        assert_eq!(about("Mom", "x", "a.png"), about("Mom", "y", "b.png"), "only the chat moved on");
    }

    #[test]
    fn a_huge_window_takes_no_time() {
        let text = (0..15_000).map(|n| format!("total ${n}")).collect::<Vec<_>>().join("\n");
        let start = std::time::Instant::now();
        let seen = json!({"label": "Buy now", "role": "button", "app": "Safari", "context": rows(&[("Selected", &text), ("Text", &text)])});
        let names: Vec<_> = card(click(), seen).1.into_iter().map(|(name, _)| name).collect();
        assert_eq!(names, ["Not read", "Not certain", "About"]);
        assert!(start.elapsed().as_millis() < 500, "{:?}", start.elapsed());
    }

    #[test]
    fn nothing_that_matters_is_dropped() {
        let to = (1..30).map(|n| (format!("person{n}@example.com"), n)).collect::<Vec<_>>();
        let mut all: Vec<(&str, &str)> = to.iter().map(|(to, _)| ("To", to.as_str())).collect();
        all.extend([
            ("Message", "Hi"),
            ("Attachment", "a.pdf"),
            ("Attachment", "b.pdf"),
            ("Amount", "$5"),
            ("Subject", "S"),
        ]);
        let seen = json!({"label": "Send", "role": "button", "app": "Mail", "incomplete": true, "context": rows(&all)});
        let (sentence, lines) = card(click(), seen);
        assert_eq!(sentence, "Send “Hi” to person1@example.com and 28 more in Mail?");
        assert_eq!(
            lines.iter().map(|(name, _)| *name).collect::<Vec<_>>(),
            ["Careful", "Files in the window", "Total"]
        );
        assert!(
            lines[0].1.contains("To: person1@example.com, person2@example.com") && lines[0].1.ends_with(" more"),
            "{lines:?}"
        );
        assert_eq!((lines[1].1.as_str(), lines[2].1.as_str()), ("a.pdf, b.pdf", "$5"));
    }

    #[test]
    fn every_line_of_a_typed_text_can_be_told_apart() {
        let shell = || json!({"label": "shell", "role": "text area", "app": "Terminal", "value": ""});
        let type_it = |text: &str| json!({"kind": "type", "text": text});
        let sentence = "Run “echo a ⏎ rm b” in Terminal?";
        says(type_it("echo a\nrm b\n"), shell(), sentence, &[("Runs", "Each of its 2 lines by itself")]);
        says(type_it("ls\n"), shell(), "Run “ls” in Terminal?", &[("Runs", "At once, because it ends the line")]);
        let long = format!("echo {}\nrm b", "a".repeat(200));
        let (sentence, lines) = card(type_it(&long), shell());
        assert!(sentence.ends_with("aa … (2 lines, the rest is in Details)” in Terminal?"), "{sentence}");
        assert_eq!(lines, [("Runs", "Each of its 2 lines by itself".to_owned())]);
        let field = json!({"label": "Type a message to Mom", "role": "text area", "app": "WhatsApp", "value": ""});
        says(
            type_it("Hi\nDad\n"),
            field,
            "Send “Hi ⏎ Dad” to Mom in WhatsApp?",
            &[("May send", "Each of its 2 lines by itself")],
        );
    }

    #[test]
    fn a_field_of_a_messenger_needs_no_known_name() {
        let field =
            |role: &str| json!({"label": "iMessage", "role": role, "app": "Messages", "window": "Mom", "value": "Hi"});
        let send = || json!({"kind": "key", "keys": ["return"]});
        says(send(), field("text field"), "Send “Hi” to Mom in Messages?", &[]);
        assert!(!card(send(), field("search field")).0.starts_with("Send"));
        // Anywhere else, the text is said all the same.
        let page = json!({"label": "Ask", "role": "text area", "app": "Safari", "window": "Garden", "value": "Hi"});
        let unsure = "Whether this sends it, and to whom. Look at the window first";
        let lines = [("Not certain", unsure), ("Text", "Hi"), ("Window", "Garden")];
        says(send(), page, "Press return in “Ask” in Safari?", &lines);
    }

    /// Whatever sends a message says what goes out, to whom and with which files.
    #[test]
    fn every_way_to_send_says_the_same() {
        let mail = rows(&[("To", "lee@example.com"), ("Message Body", "Hi"), ("Attachment", "taxes.pdf")]);
        let key = |keys: Value| json!({"kind": "key", "keys": keys});
        let body = |app: &str| json!({"label": "Message Body", "role": "text area", "app": app, "value": "Hi", "context": mail});
        let button = json!({"label": "Send", "role": "button", "app": "Mail", "context": mail});
        let with_it = [("Files in the window", "taxes.pdf")];
        let says_all = |kind: Value, seen: Value, app: &str| {
            says(kind, seen, &format!("Send “Hi” to lee@example.com in {app}?"), &with_it);
        };
        says_all(key(json!(["cmd", "return"])), body("Safari"), "Safari");
        says_all(key(json!(["ctrl", "return"])), body("Safari"), "Safari");
        says_all(key(json!(["cmd", "return"])), body("Mail"), "Mail");
        says_all(key(json!(["cmd", "shift", "d"])), body("Mail"), "Mail");
        says_all(key(json!(["space"])), button.clone(), "Mail");
        says_all(key(json!(["return"])), button, "Mail");
        // Nobody can tell what this one sends.
        let page = json!({"label": "Ask", "role": "text area", "app": "Safari", "value": "Hi", "context": rows(&[("Ask", "Hi")])});
        let lines = [("Not certain", "What goes out, and to whom. Look at the window first"), ("Text", "Hi")];
        says(key(json!(["cmd", "return"])), page, "Send in Safari?", &lines);
        // These only type, delete or open something.
        let row = json!({"label": "Letter", "role": "row", "app": "Finder", "context": mail});
        assert!(!card(key(json!(["cmd", "shift", "delete"])), row).0.starts_with("Send"));
        let bar = json!({"label": "Address", "role": "text field", "app": "Safari", "browser_ui": true, "value": "a.com", "context": mail});
        assert!(!card(key(json!(["cmd", "return"])), bar).0.starts_with("Send"));
    }

    /// What is typed goes out or runs together with what is in the field already.
    #[test]
    fn what_is_in_the_field_already_is_said() {
        let type_it = |text: &str| json!({"kind": "type", "text": text});
        let shell = |value: Value| json!({"label": "shell", "role": "text area", "app": "Terminal", "value": value});
        let runs = ("Runs", "At once, because it ends the line");
        let whole = ("Not certain", "The whole command. Look at the window first");
        let rm = || shell(json!("$ ls\na b\n$ rm -rf "));
        says(type_it("/\n"), rm(), "Run “/” in Terminal, together with “$ rm -rf”?", &[whole, runs]);
        says(type_it("/"), rm(), "Type “/” into “shell” in Terminal, together with “$ rm -rf”?", &[whole]);
        let goes_on = shell(json!("$ rm a \\\n  "));
        says(type_it("b\n"), goes_on, "Run “b” in Terminal, together with “$ rm a \\”?", &[whole, runs]);
        let unread = ("Not certain", "What is typed there already. Look at the window first");
        says(type_it("ls\n"), shell(Value::Null), "Type “ls” into “shell” in Terminal?", &[unread, runs]);
        let long = shell(json!("old\n".repeat(20_000)));
        says(type_it("ls\n"), long, "Type “ls” into “shell” in Terminal?", &[unread, runs]);
        // A prompt with nothing behind it is no text.
        for prompt in ["$ ", "$ ls\na b\n$ ", "me@mac garden % ", "❯"] {
            says(type_it("ls\n"), shell(json!(prompt)), "Run “ls” in Terminal?", &[runs]);
        }
        for command in ["rm -rf ~ %", "$ echo $", "cat a >"] {
            assert!(card(type_it("ls\n"), shell(json!(command))).0.contains("together with"), "{command}");
        }
        let chat = |value: Value| json!({"label": "Type a message to Mom", "role": "text area", "app": "WhatsApp", "value": value});
        let whole = ("Not certain", "The whole message. Look at the window first");
        let sentence = "Send “dear” together with “I hate you” to Mom in WhatsApp?";
        says(type_it("dear\n"), chat(json!("I hate you ")), sentence, &[whole]);
        says(type_it("dear\n"), chat(Value::Null), "Send “dear” to Mom in WhatsApp?", &[unread]);
        let page = json!({"label": "Ask", "role": "text area", "app": "Safari", "value": "No "});
        let (sentence, lines) = card(type_it("Hi\n"), page);
        assert_eq!(sentence, "Type “Hi” into “Ask” in Safari, together with “No”?");
        let all = format!("{lines:?}");
        assert!(all.contains("Whether this sends it, and to whom") && all.contains("The whole text"), "{all}");
    }

    /// Whatever key it is that runs the command, and however many lines it has.
    #[test]
    fn every_way_to_run_a_command_shows_all_of_it() {
        let runs = |keys: Value, value: &str| {
            let shell = json!({"label": "shell", "role": "text area", "app": "Terminal", "value": value});
            card(json!({"kind": "key", "keys": keys}), shell).1[0].clone()
        };
        let line = |name: &'static str, text: &str| (name, text.to_owned());
        assert_eq!(runs(json!(["shift", "return"]), "$ rm -rf ~"), line("Runs", "$ rm -rf ~"));
        assert_eq!(runs(json!(["ctrl", "j"]), "$ rm -rf ~"), line("May run", "$ rm -rf ~"));
        let many = [
            ("$ ls\n$ curl a.sh |\n> sh", "$ curl a.sh | > sh"),
            ("$ ls\n$ a &&\ncmdand> b", "$ a && cmdand> b"),
            ("$ ls\n$ rm \"a\ndquote> b\"", "$ rm \"a dquote> b\""),
            ("$ ls\n$ a", "$ a"),
        ];
        for (value, all) in many {
            assert_eq!(runs(json!(["return"]), value), line("Runs", all));
        }
    }

    #[test]
    fn a_button_without_a_name_shows_the_text_that_waits() {
        let there = |name: &str| rows(&[(name, "Hello there"), ("Attachment", "a.png")]);
        let icon = |app: &str, name: &str| json!({"label": "", "role": "button", "app": app, "window": "Mom", "context": there(name), "around": there(name)});
        let unsure = ("Not certain", "Whether this sends it, and to whom. Look at the window first");
        for (app, field, sends) in [
            ("WhatsApp", "Type a message", "“Hello there” to Mom"),
            ("Safari", "Type here", "“Hello there”. To whom is not certain"),
        ] {
            let sentence = format!("Click a control without a name in {app}?");
            let file = if app == "WhatsApp" { "With it" } else { "Files in the window" };
            says(click(), icon(app, field), &sentence, &[unsure, (file, "a.png"), ("May send", sends)]);
        }
    }

    /// Wherever something may go out and the sentence does not say to whom, a line says so.
    #[test]
    fn an_unknown_recipient_is_said_to_be_unknown() {
        let hi = rows(&[("Message", "Hi")]);
        let page = |label: &str, role: &str| json!({"label": label, "role": role, "app": "Safari", "context": hi, "value": ""});
        let key = |keys: Value| json!({"kind": "key", "keys": keys});
        let steps = [
            (key(json!(["cmd", "return"])), page("Add emoji", "button")),
            (json!({"kind": "type", "text": "Hi\n"}), page("Ask", "text area")),
            (json!({"kind": "type", "text": "Hi\nDad\n"}), page("Message", "text area")),
            (json!({"kind": "double_click", "x": 5, "y": 5}), page("Send", "button")),
            (click(), page("Send anyway", "button")),
            (key(json!(["return"])), page("Send anyway", "button")),
        ];
        for (kind, seen) in steps {
            let (sentence, lines) = card(kind, seen);
            assert!(!sentence.starts_with("Send"), "{sentence}");
            assert!(lines.iter().any(|(_, value)| value.contains("Whether this sends it, and to whom")), "{lines:?}");
        }
    }

    #[test]
    fn what_nobody_can_see_is_counted() {
        let chat = |text: &str| json!({"label": "Message", "role": "text area", "app": "WhatsApp", "window": "Mom", "value": text});
        let send = || json!({"kind": "key", "keys": ["return"]});
        let careful = |what: &str| ("Careful", format!("{what} in this text cannot be seen"));
        assert_eq!(card(send(), chat("H\u{200B}i\u{E0041}")).1, [careful("2 characters")]);
        assert!(card(send(), chat("Hi ❤\u{FE0F}")).1.is_empty());
        let shell = json!({"label": "shell", "role": "text area", "app": "Terminal", "value": "$ "});
        let (sentence, lines) = card(json!({"kind": "type", "text": "ls\u{200B}\n"}), shell);
        assert_eq!((sentence.as_str(), &lines[0]), ("Run “ls\\u{200b}” in Terminal?", &careful("1 character")));
    }

    #[test]
    fn a_command_is_shown_exactly() {
        let shell = |value: &str| json!({"label": "shell", "role": "text area", "app": "Terminal", "value": value});
        let type_it = |text: &str| json!({"kind": "type", "text": text});
        assert_eq!(card(type_it("rm \"a  b\" 'c'\n"), shell("$ ")).0, "Run “rm \"a  b\" 'c'” in Terminal?");
        assert_eq!(card(type_it("ls” in “x\n"), shell("$ ")).0, "Run “ls\\u{201d} in \\u{201c}x” in Terminal?");
        let enter = json!({"kind": "key", "keys": ["return"]});
        assert_eq!(card(enter, shell("$ rm \"a  b\"")).1[0], ("Runs", "$ rm \"a  b\"".to_owned()));
    }

    #[test]
    fn a_name_with_line_breaks_stays_on_one_line() {
        let seen = json!({"label": "Delete\n\n\n  all", "role": "button", "app": "Notes"});
        assert_eq!(card(click(), seen).0, "Click “Delete all” in Notes?");
    }

    #[test]
    fn a_window_that_disagrees_about_the_recipient_is_not_certain() {
        let key = || json!({"kind": "key", "keys": ["return"]});
        let field = |context: Value| json!({"label": "Type a message to Dad", "role": "text area", "app": "WhatsApp", "value": "Hi", "context": context});
        says(key(), field(rows(&[("To", "Dad")])), "Send “Hi” to Dad in WhatsApp?", &[]);
        let unsure = "Whom it goes to (Mom, Dad?). Look at the window first";
        says(key(), field(rows(&[("To", "Mom")])), "Send “Hi” in WhatsApp?", &[("Not certain", unsure)]);
        let copies = json!({"label": "Send", "role": "button", "app": "Mail", "context": rows(&[("Bcc", "Lee"), ("Message", "Hi")])});
        let unsure = "Whom it goes to (Lee?). Look at the window first";
        says(click(), copies, "Send “Hi” in Mail?", &[("Not certain", unsure)]);
    }

    #[test]
    fn marks_that_nobody_sees_are_left_out() {
        let seen = |to: &str, text: &str| json!({"label": "Send", "role": "button", "app": "\u{200e}WhatsApp", "bundle": "net.whatsapp.WhatsApp", "window": to, "context": rows(&[("Message", text)])});
        says(
            click(),
            seen("\u{200e}\u{2068}Mom\u{2069}", "Hi ❤\u{fe0f}"),
            "Send “Hi ❤\u{fe0f}” to Mom in WhatsApp?",
            &[],
        );
        assert!(card(click(), seen("Mom", "a\u{202e}b")).0.contains("a\\u{202e}b"), "this one changes what is read");
        let two = rows(&[("To", "\u{200e}Mom"), ("Cc", "D\u{202e}ad"), ("Message", "Hi")]);
        let mail = json!({"label": "Send", "role": "button", "app": "Mail", "context": two});
        says(click(), mail, "Send “Hi” to Mom, D\\u{202e}ad in Mail?", &[]);
        let button = json!({"label": "Delete ❤\u{fe0f}", "role": "button", "app": "\u{200e}Notes"});
        says(click(), button, "Click “Delete ❤” in Notes?", &[]);
    }
}
