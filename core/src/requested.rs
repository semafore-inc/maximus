//! A message that the person asked for in so many words: to whom, and what it says.
//!
//! Such a message goes out without a question. The server says what was asked for, and the server is not trusted. So this
//! holds only if the real screen shows exactly that: the open chat belongs to this person, and the field holds these words.
//! Whatever is not certain leads to the question.

use serde_json::Value;

use crate::action::{Action, Kind};
use crate::observed::{Observed, Place};
use crate::{apps, safety, text, words};

/// What the server says that the person asked for.
#[derive(Clone, Debug, PartialEq)]
pub struct Requested {
    /// The person or group it goes to, as the person called them.
    pub to: String,
    /// All of the message.
    pub text: String,
}

const LONGEST_NAME: usize = 80;
pub(crate) const LONGEST_MESSAGE: usize = 2_000;

/// The same words, however they are spaced.
fn normal(text: &str) -> String {
    text::plain(text).split_whitespace().collect::<Vec<_>>().join(" ")
}

impl Requested {
    /// Nothing if any of it is missing, so that the step asks.
    pub(crate) fn parse(value: Option<&Value>) -> Option<Self> {
        let part = |name: &str, max: usize| {
            let given = value?.get(name)?.as_str()?;
            (given.chars().count() <= max && !normal(given).is_empty()).then(|| normal(given))
        };
        let requested = Self { to: part("to", LONGEST_NAME)?, text: part("text", LONGEST_MESSAGE)? };
        (!text::words(&requested.to).is_empty()).then_some(requested)
    }

    /// The step sends this message to this person, and nothing else. Otherwise, one word for what does not fit. It says
    /// nothing about what is on the screen, so the app may write it to a log.
    pub(crate) fn check(&self, action: &Action, seen: &Observed) -> Result<(), &'static str> {
        let place = &seen.at;
        // A file or another recipient could be in the part that was not read. What is around the field is enough: the rest
        // is the history of the chat, which may be long and name files that were sent before.
        let whole = seen.context.as_ref().filter(|c| !c.is_empty() && !seen.incomplete && !seen.too_much_context);
        let near = seen.around.as_ref().or(whole);
        let brings_a_file = near.into_iter().flatten().any(|(name, _)| names_a_file(name));
        let is_field = safety::is_a_text_field(place);
        let holds = |value: Option<&str>, wanted: &str| value.is_some_and(|value| normal(value) == wanted);
        // Every name of the field with the message.
        let own = || std::iter::once(&place.label).chain(&place.names).map(String::as_str).collect::<Vec<_>>();
        let (sends, has_text, field) = match &action.kind {
            Kind::Key { chord } => {
                (is_field && chord.is(&[], "return"), holds(seen.value.as_deref(), &self.text), own())
            }
            Kind::Type { text, .. } => {
                // Every line of it would be a message of its own.
                let is_one = !text.trim().contains(text::is_line_break) && normal(text) == self.text;
                (is_field, is_one && holds(seen.value.as_deref(), ""), own())
            }
            Kind::Click { name: "click", .. } => {
                let holding = entries(seen).filter(|(_, value)| holds(Some(value), &self.text));
                let names: Vec<&str> = holding.map(|(name, _)| name.as_str()).collect();
                (only_sends(place), !names.is_empty(), names)
            }
            _ => (false, false, Vec::new()),
        };
        let checks = [
            (is_a_chat(seen), "app"),
            (place.found && !place.has_unread_names && sends, "step"),
            (near.is_some(), "not_read"),
            (!brings_a_file, "file"),
            (has_text, "text"),
            (self.is_open(&field, seen), "recipient"),
        ];
        checks.into_iter().find(|(fits, _)| !fits).map_or(Ok(()), |(_, reason)| Err(reason))
    }

    /// The person's own words name whom it goes to.
    pub(crate) fn is_named_in(&self, said: &[String]) -> bool {
        has(said, &text::words(&self.to))
    }

    /// They name the whole message as well.
    pub(crate) fn is_all_in(&self, said: &[String]) -> bool {
        let message = text::words(&self.text);
        self.is_named_in(said) && !message.is_empty() && has(said, &message)
    }

    /// The chat with this person is the open one, going by the names of the message field, the window's title or a line for
    /// the recipient. A field for a caption sends a file as well, and that may be shown away from the field.
    fn is_open(&self, field: &[&str], seen: &Observed) -> bool {
        let has_word = |name: &str, wanted: &str| text::words(name).iter().any(|word| word == wanted);
        let names_them = field.iter().any(|name| self.names(name));
        let is_message = field.iter().any(|name| words::names_a_message(name) || has_word(name, "imessage"));
        if !(names_them || is_message) || field.iter().any(|name| has_word(name, "caption")) {
            return false;
        }
        let is_this = |name: &str| text::words(name) == text::words(&self.to);
        let mut addressed = entries(seen).filter(|(name, _)| is_recipient(name)).peekable();
        if addressed.peek().is_some() {
            return addressed.all(|(_, value)| is_this(value));
        }
        // The title of a page can say anything, and that of a messenger names the chat.
        names_them || (apps::is_messenger(&seen.at) && seen.window.as_deref().is_some_and(is_this))
    }

    /// `Type a message to Mom`, and not `Type a message to Mom and Dad`.
    fn names(&self, field: &str) -> bool {
        let (words, to) = (text::words(field), text::words(&self.to));
        words
            .strip_suffix(to.as_slice())
            .is_some_and(|before| !before.is_empty() && before.iter().all(|word| comes_before_a_name(word)))
    }
}

fn has(said: &[String], words: &[String]) -> bool {
    said.windows(words.len()).any(|part| part == words)
}

/// All that was read of the window.
fn entries(seen: &Observed) -> impl Iterator<Item = &(String, String)> {
    seen.context.iter().chain(&seen.around).flatten()
}

pub(crate) fn is_a_chat(seen: &Observed) -> bool {
    let is_page = apps::is_browser(&seen.at) && !seen.browser_ui;
    apps::is_messenger(&seen.at) || (is_page && seen.window.as_deref().is_some_and(apps::is_messenger_page))
}

/// In the name of a message field, such as `Type a message to Mom`.
pub(crate) fn comes_before_a_name(word: &str) -> bool {
    const BEFORE: &str = "type write send enter a new message messages text to with chat reply imessage
        nachricht an schreibe eine mensaje para escribe un mensagem escreva uma message pour écrire à";
    BEFORE.split_whitespace().any(|known| known == word)
}

/// A line for whom a message goes to.
pub(crate) fn is_recipient(name: &str) -> bool {
    matches!(text::words(name).join(" ").as_str(), "to" | "recipient" | "recipients" | "an" | "à" | "para")
}

/// Something besides the words goes out as well.
pub(crate) fn names_a_file(name: &str) -> bool {
    text::words(name).iter().any(|w| matches!(w.as_str(), "file" | "files" | "attachment" | "attachments" | "attached"))
}

const SEND: &str = "send senden absenden envoyer enviar invia inviare verzenden versturen skicka wyślij отправить
    надіслати gönder kirim gửi 送信 发送 發送 보내기 전송";

/// It says that it sends, whatever else it says.
pub(crate) fn says_it_sends(place: &Place) -> bool {
    place.any_name(|name| text::words(name).iter().any(|word| SEND.split_whitespace().any(|known| known == word)))
}

/// A button that sends a message and says nothing else, such as an amount.
pub(crate) fn only_sends(place: &Place) -> bool {
    const WITH_IT: &str = "message now text enter return nachricht";
    let is_in = |list: &str, word: &str| list.split_whitespace().any(|known| known == word);
    let sends = |name: &str| {
        let words = text::words(name);
        words.iter().any(|w| is_in(SEND, w)) && words.iter().all(|w| is_in(SEND, w) || is_in(WITH_IT, w))
    };
    sends(&place.label) && place.names.iter().all(|name| sends(name) || !words::button_is_serious(name))
}
