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
const LONGEST_MESSAGE: usize = 2_000;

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
        // A file or another recipient could be in the part that was not read.
        let is_read =
            seen.context.as_ref().is_some_and(|c| !c.is_empty()) && !seen.incomplete && !seen.too_much_context;
        let brings_a_file = seen.context.iter().flatten().any(|(name, _)| names_a_file(name));
        let is_field = safety::is_a_text_field(place);
        let holds = |value: Option<&str>, wanted: &str| value.is_some_and(|value| normal(value) == wanted);
        let (sends, has_text, is_open) = match &action.kind {
            Kind::Key { chord } => {
                (is_field && chord.is(&[], "return"), holds(seen.value.as_deref(), &self.text), self.is_open(seen))
            }
            Kind::Type { text, .. } => {
                // Every line of it would be a message of its own.
                let is_one = !text.trim().contains(text::is_line_break) && normal(text) == self.text;
                (is_field, is_one && holds(seen.value.as_deref(), ""), self.is_open(seen))
            }
            Kind::Click { name: "click", .. } => {
                let mut fields = seen.context.iter().flatten().filter(|(_, value)| holds(Some(value), &self.text));
                let has_text = fields.clone().next().is_some();
                (only_sends(place), has_text, self.is_open(seen) || fields.any(|(name, _)| self.names(name)))
            }
            _ => (false, false, false),
        };
        let checks = [
            (is_a_chat(seen), "app"),
            (place.found && !place.has_unread_names && sends, "step"),
            (is_read, "not_read"),
            (!brings_a_file, "file"),
            (has_text, "text"),
            (is_open, "recipient"),
        ];
        checks.into_iter().find(|(fits, _)| !fits).map_or(Ok(()), |(_, reason)| Err(reason))
    }

    /// The person's own words name whom it goes to.
    pub(crate) fn is_named_in(&self, said: &[String]) -> bool {
        let to = text::words(&self.to);
        said.windows(to.len()).any(|part| part == to)
    }

    /// The chat with this person is the open one, going by the field, the window's title or a line for the recipient.
    fn is_open(&self, seen: &Observed) -> bool {
        let is_recipient = |name: &str| {
            matches!(text::words(name).join(" ").as_str(), "to" | "recipient" | "recipients" | "an" | "à" | "para")
        };
        let addressed: Vec<&str> =
            seen.context.iter().flatten().filter(|(n, _)| is_recipient(n)).map(|(_, value)| value.as_str()).collect();
        let is_this = |name: &str| text::words(name) == text::words(&self.to);
        if !addressed.is_empty() {
            return addressed.into_iter().all(is_this);
        }
        // The title of a page can say anything, and that of a messenger names the chat.
        let by_title = apps::is_messenger(&seen.at) && seen.window.as_deref().is_some_and(is_this);
        by_title || (safety::is_a_text_field(&seen.at) && seen.at.any_name(|name| self.names(name)))
    }

    /// `Type a message to Mom`, and not `Type a message to Mom and Dad`.
    fn names(&self, field: &str) -> bool {
        const BEFORE: &str = "type write send enter a new message messages text to with chat reply imessage
            nachricht an schreibe eine mensaje para escribe un mensagem escreva uma message pour écrire à";
        let (words, to) = (text::words(field), text::words(&self.to));
        words.strip_suffix(to.as_slice()).is_some_and(|before| {
            !before.is_empty() && before.iter().all(|word| BEFORE.split_whitespace().any(|known| known == word))
        })
    }
}

fn is_a_chat(seen: &Observed) -> bool {
    let is_page = apps::is_browser(&seen.at) && !seen.browser_ui;
    apps::is_messenger(&seen.at) || (is_page && seen.window.as_deref().is_some_and(apps::is_messenger_page))
}

/// Something besides the words goes out as well.
fn names_a_file(name: &str) -> bool {
    text::words(name).iter().any(|w| matches!(w.as_str(), "file" | "files" | "attachment" | "attachments" | "attached"))
}

/// A button that sends a message and says nothing else, such as an amount.
fn only_sends(place: &Place) -> bool {
    const SEND: &str = "send senden absenden envoyer enviar invia inviare verzenden versturen skicka wyślij отправить
        надіслати gönder kirim gửi 送信 发送 發送 보내기 전송";
    const WITH_IT: &str = "message now text enter return nachricht";
    let is_in = |list: &str, word: &str| list.split_whitespace().any(|known| known == word);
    let sends = |name: &str| {
        let words = text::words(name);
        words.iter().any(|w| is_in(SEND, w)) && words.iter().all(|w| is_in(SEND, w) || is_in(WITH_IT, w))
    };
    sends(&place.label) && place.names.iter().all(|name| sends(name) || !words::button_is_serious(name))
}
