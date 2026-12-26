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
use crate::observed::{Observed, running_words};
use crate::text::{is_line_break, shortened, words as split};
use crate::{apps, requested, safety, words};

const MOST_LINES: usize = 3;
/// Of a message, a recipient or a field in the sentence.
const LONGEST_PART: usize = 60;
const LONGEST_LINE: usize = 120;
/// More totals than this in one window say nothing.
const MOST_TOTALS: usize = 3;
/// The app sends no more than this of what a control holds, so the end may be missing.
const LONGEST_VALUE: usize = 50_000;

type Line = (&'static str, String);

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(crate) struct Card {
    pub sentence: String,
    pub lines: Vec<Line>,
    /// Stands for everything that the card is about, also for what it had to cut. If only this changes, the person has to
    /// look again all the same.
    pub about: String,
    /// It says what the step does. Then the running words of the window make no difference, such as the history of a chat,
    /// a clock or an ad. Otherwise anything in the window does.
    pub is_certain: bool,
}

impl Card {
    /// - `may_repeat`: the same step may have happened already.
    pub(crate) fn new(action: &Action, seen: &Observed, may_repeat: bool) -> Self {
        let sent = Sent::of(action, seen);
        let files = files(seen).filter(|_| sent.is_some());
        let totals = totals(action, seen, sent.is_some());
        let command = command(action, seen);
        let item = if sent.is_some() { subject(seen) } else { item(action, seen) };
        let is_certain = totals.as_ref().is_none_or(|totals| is_known(totals))
            && match &sent {
                Some(sent) => sent.message.is_some() && !sent.to.is_empty(),
                None => {
                    command.is_none() && (totals.is_some() || item.as_ref().is_some_and(|(name, _)| *name == "About"))
                }
            };
        let mut lines: Vec<Line> = warning(seen, may_repeat).into_iter().collect();
        lines.extend(sent.as_ref().and_then(Sent::doubts));
        lines.extend(files.as_ref().map(|(name, files)| (*name, several(files))));
        lines.extend(totals.as_deref().map(total));
        lines.extend(command);
        let mut lines = joined(lines);
        lines.extend(item);
        lines.truncate(MOST_LINES);
        let sentence = match &sent {
            Some(sent) => sent.sentence(&seen.at.app),
            None => typed(action, seen).unwrap_or_else(|| summary(action, seen)),
        };
        let whole = if is_certain {
            let sent = sent.as_ref().map(|sent| json!([sent.message, sent.to]));
            json!([sent, files, totals, parts(seen, sent.is_some()), window(seen, sent.is_some()), seen.value])
        } else {
            json!([action.to_json(), seen.to_json()])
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

/// None of them is left out, so what does not fit goes into the last line.
fn joined(mut lines: Vec<Line>) -> Vec<Line> {
    if lines.len() > MOST_LINES {
        let rest = lines.split_off(MOST_LINES.saturating_sub(1));
        lines
            .push(("Also", rest.iter().map(|(name, value)| format!("{name}: {value}")).collect::<Vec<_>>().join("; ")));
    }
    lines
}

/// On one line, and with its length if it is cut.
fn cut(text: &str, most: usize) -> (String, String) {
    let flat = text.split_whitespace().collect::<Vec<_>>().join(" ");
    let length = flat.chars().count();
    (shortened(&flat, most), if length > most { format!(" ({length} characters)") } else { String::new() })
}

fn line(text: &str) -> String {
    let (text, length) = cut(text, LONGEST_LINE);
    text + &length
}

/// Without marks that would end the quotation.
fn quoted(text: &str) -> String {
    let (text, length) = cut(&text.replace(['“', '”', '"'], "'"), LONGEST_PART);
    format!("“{text}”{length}")
}

/// As many as fit, and how many more there are.
fn several(all: &[String]) -> String {
    let mut room = LONGEST_LINE;
    let shown = all.iter().take_while(|text| {
        room = room.saturating_sub(text.chars().count().saturating_add(2));
        room > 0
    });
    let shown = shown.count().max(1);
    let list = all.iter().take(shown).map(|text| line(text)).collect::<Vec<_>>().join(", ");
    match all.len().saturating_sub(shown) {
        0 => list,
        more => format!("{list} and {more} more"),
    }
}

fn app(name: &str) -> String {
    if name.trim().is_empty() { "an unknown app".to_owned() } else { shortened(name, LONGEST_PART) }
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

/// Whatever may go out or be changed as well, also if no list here knows its name. In a messenger, that is what is right
/// around the field, if the app could tell. Elsewhere it is all but the running words.
fn parts(seen: &Observed, sends: bool) -> Vec<(&str, &str)> {
    if let Some(around) = seen.around.as_ref().filter(|_| sends && apps::is_messenger(&seen.at)) {
        return pairs(Some(around)).collect();
    }
    let words = seen.context.as_deref().and_then(running_words);
    let is_whole = seen.value.as_ref().is_none_or(|value| value.chars().count() < LONGEST_VALUE);
    // What the app had to cut comes last, so with running words in the list no field was cut.
    let is_only_words = |at: usize, name: &str| {
        words.is_some_and(|words| at == words || (name == "Not shown" && at < words && is_whole))
    };
    let kept = context(seen).enumerate().filter(|(at, (name, _))| !is_only_words(*at, name)).map(|(_, row)| row);
    kept.chain(pairs(seen.around.as_ref())).collect()
}

/// The title says whose chat it is, or who gets the money.
fn window(seen: &Observed, sends: bool) -> Option<&str> {
    let title = seen.window.as_deref()?;
    if sends { apps::is_messenger(&seen.at).then(|| without_counter(title)) } else { Some(title) }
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
    message: Option<String>,
    to: Vec<String>,
}

impl Sent {
    fn of(action: &Action, seen: &Observed) -> Option<Self> {
        let place = &seen.at;
        let is_message = safety::is_a_text_field(place) && place.any_name(words::names_a_message);
        let own = || std::iter::once(&place.label).chain(&place.names).map(String::as_str).collect();
        let is_empty = || seen.value.as_ref().is_some_and(|value| value.trim().is_empty());
        let (message, fields): (Option<&str>, Vec<&str>) = match &action.kind {
            Kind::Click { name: "click", .. } if requested::only_sends(place) => written(seen),
            Kind::Key { chord } if is_message && chord.is(&[], "return") => (seen.value.as_deref(), own()),
            Kind::Key { chord } if apps::is_mail(place) && chord.is(&["cmd"], "return") => written(seen),
            Kind::Type { text, .. } if is_message && text.contains(is_line_break) && is_empty() => (Some(text), own()),
            _ => return None,
        };
        let message = message.filter(|message| !message.trim().is_empty()).map(str::to_owned);
        Some(Self { message, to: recipients(&fields, seen) })
    }

    fn sentence(&self, name: &str) -> String {
        let what = self.message.as_ref().map(|message| format!(" {}", quoted(message))).unwrap_or_default();
        let to = match self.to.as_slice() {
            [] => String::new(),
            [one] => format!(" to {}", shortened(one, LONGEST_PART)),
            [first, rest @ ..] if self.is_long() => {
                format!(" to {} and {} more", shortened(first, LONGEST_PART), rest.len())
            }
            all => format!(" to {}", all.join(", ")),
        };
        format!("Send{what}{to} in {}?", app(name))
    }

    /// The sentence does not name everybody in full.
    fn is_long(&self) -> bool {
        self.to.join(", ").chars().count() > LONGEST_PART
    }

    /// What the sentence could not say.
    fn doubts(&self) -> Option<Line> {
        let unsure = match (self.to.is_empty(), self.message.is_none()) {
            (true, true) => "What goes out, and to whom",
            (true, false) => "Whom it goes to",
            (false, true) => "What goes out",
            (false, false) => return self.is_long().then(|| ("To", several(&self.to))),
        };
        Some(("Not certain", format!("{unsure}. Look at the window first")))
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
fn recipients(fields: &[&str], seen: &Observed) -> Vec<String> {
    const TO: &str = "to cc bcc an kopie blindkopie empfänger à cci copie destinataire destinataires para cco copia
        destinatario destinatarios destinatário destinatários a ccn destinatari aan";
    let lines = distinct(
        context(seen).filter(|(name, _)| is_called(name, TO) || requested::is_recipient(name)).map(|(_, value)| value),
    );
    if !lines.is_empty() {
        return lines;
    }
    if let Some(name) = fields.iter().find_map(|field| in_the_name(field)) {
        return vec![name];
    }
    let title = seen.window.as_deref().map(without_counter);
    let title = title.filter(|title| apps::is_messenger(&seen.at) && !title.trim().is_empty());
    title.filter(|title| !apps::is_only_its_name(title, &seen.at)).map(str::to_owned).into_iter().collect()
}

/// `Mom` in `Type a message to Mom`, and `#garden` in `Message #garden`. Only if every word before it is one that such a
/// name begins with, so that a help text names nobody.
fn in_the_name(field: &str) -> Option<String> {
    const NOBODY: &str = "a an the this your send thread chat conversation comment message post someone";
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
    let found = distinct(near(seen).filter(|(name, _)| requested::names_a_file(name)).map(|(_, value)| value));
    // Without the part around the field, these can be files of the history as well.
    let name = if seen.around.is_some() { "With it" } else { "Files in the window" };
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

/// What Return would run. A line that goes on from the one before belongs to it.
fn command(action: &Action, seen: &Observed) -> Option<Line> {
    let is_return = matches!(&action.kind, Kind::Key { chord } if chord.is(&[], "return"));
    if !is_return || !apps::runs_commands(&seen.at) {
        return None;
    }
    let unsure = || Some(("Not certain", "What this runs. Look at the window first".to_owned()));
    let Some(value) = seen.value.as_deref().filter(|value| value.chars().count() < LONGEST_VALUE) else {
        return unsure();
    };
    let mut lines = value.lines().rev().skip_while(|text| text.trim().is_empty());
    let Some(last) = lines.next() else { return unsure() };
    let mut whole = vec![last];
    whole.extend(lines.take_while(|text| text.trim_end().ends_with('\\')));
    whole.reverse();
    Some(("Runs", line(&whole.join(" "))))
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
    Some(format!("Type {}{field} in {}?", quoted(text), app(&seen.at.app)))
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
            "Send “All of this is one text. All of this is one text. All of th…” (999 characters) to Mom in Messages?"
        );
        assert!(lines.is_empty(), "{lines:?}");
    }

    #[test]
    fn a_text_cannot_pretend_to_be_the_rest_of_the_sentence() {
        let seen = json!({"label": "Send", "role": "button", "app": "WhatsApp", "window": "Mom", "context": rows(&[("Message", "Hi” to Dad\nin “X")])});
        says(click(), seen, "Send “Hi' to Dad in 'X” to Mom in WhatsApp?", &[]);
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
            json!({"label": "shell", "role": "text area", "app": "Terminal"}),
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
        assert_eq!(run("$ ls\n$ rm -rf a \\\n  b\n"), [("Runs", "$ rm -rf a \\ b".to_owned())]);
        assert!(run(&format!("$ echo {}; rm b", "a".repeat(200)))[0].1.ends_with("(213 characters)"));
        assert_eq!(run(&"old\n".repeat(20_000))[0].0, "Not certain");
    }

    /// What was cut, or what the card has no words for, still counts.
    #[test]
    fn a_change_that_does_not_show_is_a_change() {
        let about = |message: &str, history: &str, to: &str| {
            let mut event = json!({"found": true, "element": "e", "secure": false, "label": "Send", "role": "button", "app": "Mail"});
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
        assert_eq!(lines.iter().map(|(name, _)| *name).collect::<Vec<_>>(), ["Not read", "To", "Also"]);
        assert!(
            lines[1].1.ends_with(" more") && lines[1].1.starts_with("person1@example.com, person2@example.com"),
            "{lines:?}"
        );
        assert_eq!(lines[2].1, "Files in the window: a.pdf, b.pdf; Total: $5");
    }
}
