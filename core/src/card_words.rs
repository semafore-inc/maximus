//! Words that only help to say what a step does on a card. None of them decides whether it asks the
//! first time. If they know the message and the recipient in a messenger, the rest of the window does not make it ask again.

use crate::observed::{Observed, Place};
use crate::{apps, text, words};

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

/// A button that sends a message and says nothing else, such as an amount.
pub(crate) fn only_sends(place: &Place) -> bool {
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
