//! Word lists for judging a control by its label.
//!
//! A step asks only if its control says that it sends or publishes something, moves money, deletes for good, runs or
//! installs a program, or grants access or signs. Go by what a press does: a word that only opens something, such as
//! "reply" or "email", is not in these lists.

use crate::text;

/// Serious wherever they stand in the name of a button.
const SERIOUS: &str = "
send resend submit publish republish retweet repost tweet broadcast airdrop
buy purchase pay donate subscribe preorder refund withdraw
delete erase wipe shred purge destroy expunge discard overwrite
install reinstall uninstall
allow grant authorize authorise permit approve agree consent
senden absenden abschicken verschicken kaufen bestellen bezahlen zahlungspflichtig löschen installieren veröffentlichen
überweisen abonnieren erlauben zustimmen
envoyer acheter commander payer supprimer effacer installer autoriser publier virement abonner
enviar comprar pagar pedir eliminar borrar instalar permitir publicar transferir suscribirse
excluir apagar assinar
invia inviare acquista acquistare compra paga ordina elimina installa consenti pubblica trasferisci
verzenden versturen kopen betalen verwijderen installeren toestaan
skicka köp betala radera installera slet
wyślij kup zapłać usuń zainstaluj zamów
gönder satın öde sil
отправить купить оплатить заказать удалить установить разрешить опубликовать
надіслати купити видалити встановити
إرسال شراء دفع حذف تثبيت שלח קנה מחק התקן
भेजें खरीदें हटाएं gửi mua xóa kirim beli bayar hapus
";

/// Serious only as what the control does, so at the start or after "and": `Post`, but not `New post` or `Edit post`.
const SERIOUS_FIRST: &str = "
post share transfer bid sell trade call dial facetime invite run execute deploy release trust accept replace sign
teilen partager compartir compartilhar condividi delen dela udostępnij paylaş поделиться
";

/// Languages without spaces between words. Matched anywhere in the label.
const SERIOUS_ANYWHERE: &str = "
送信 送る 購入 注文 支払 削除 インストール 許可 同意 投稿 公開
发送 發送 购买 購買 支付 付款 下单 删除 刪除 安装 安裝 允许 允許 发布 發布 提交 转账 轉帳
보내기 전송 구매 결제 주문 삭제 설치 허용 동의 게시 ส่ง ซื้อ ลบ ชำระ
";

/// Serious only as phrases.
const SERIOUS_PHRASES: [&str; 40] = [
    "dont save",
    "do not save",
    "empty trash",
    "empty the trash",
    "empty bin",
    "empty the bin",
    "place order",
    "place your order",
    "place my order",
    "order now",
    "order and pay",
    "complete order",
    "complete your order",
    "confirm order",
    "confirm your order",
    "confirm payment",
    "make payment",
    "complete payment",
    "complete booking",
    "confirm booking",
    "confirm reservation",
    "confirm transfer",
    "place bid",
    "top up",
    "start trial",
    "start free trial",
    "start my free trial",
    "one click",
    "go live",
    "close account",
    "close my account",
    "deactivate account",
    "factory reset",
    "merge pull request",
    "confirm merge",
    "push origin",
    "voice call",
    "video call",
    "audio call",
    "start call",
];

/// Serious only as the whole label.
const SERIOUS_ALONE: [&str; 2] = ["order", "get"];

/// What ends the session on this Mac, as its Apple menu calls it, by what it does. A star stands for the person's name.
const SESSION_ENDS: [&[&str]; 3] = [
    &["restart", "neustart", "redémarrer", "reiniciar", "riavvia", "herstart"],
    &["shut down", "ausschalten", "éteindre", "apagar", "apagar equipo", "desligar", "spegni", "zet uit"],
    &[
        "log out *",
        "* abmelden",
        "fermer la session *",
        "se déconnecter",
        "cerrar sesión *",
        "finalizar sessão *",
        "terminar sessão *",
        "logout",
        "esegui il logout da *",
        "log * uit",
    ],
];
const LOG_OUT: usize = 2;
const THIS_MAC: &str = "mac macbook imac computer";
const POLITE: &str = "please bitte";

/// With one of these first, a short label takes something back or turns it down: `Undo Send`, `Don't Allow`.
const TAKES_BACK: &str = "undo cancel dont never stop not nicht";

/// Accepting these is no contract.
const ABOUT_COOKIES: &str = "cookie cookies all alle";

/// `Sign` is a signature, `Sign in` is not.
const AFTER_SIGN: &str = "in up out off on";

/// They hold what goes to other people, so Return there may send it.
const MESSAGE: &str = "
message messages reply comment chat tweet post nachricht antwort antworten kommentar répondre commentaire
mensaje comentario responder mensagem comentário messaggio commento rispondi bericht reactie meddelande wiadomość
сообщение повідомлення mesaj संदेश pesan رسالة הודעה
";
const MESSAGE_ANYWHERE: &str = "メッセージ 返信 コメント 消息 訊息 讯息 信息 回复 回覆 评论 評論 메시지 댓글 ข้อความ";
const MESSAGE_PHRASES: [&str; 3] = ["whats on your mind", "whats happening", "tin nhắn"];
const SEARCH: &str =
    "search find filter suche suchen durchsuchen rechercher recherche buscar cerca pesquisar zoeken sök
szukaj поиск пошук ara cari";
const SEARCH_ANYWHERE: &str = "検索 搜索 搜尋 검색 ค้นหา";

/// These put one thing in the bin, in an app that has one. Anything more in the name, such as `permanently`, asks.
const DELETE: &str = "delete trash löschen supprimer eliminar";
const DELETED_THING: &str =
    "the this selected note notes notiz notizen nota notas message messages nachricht nachrichten mensaje mensajes
email mail";
/// What a window is called that shows the bin, in the languages above.
const BIN: &str = "trash bin deleted papierkorb gelöscht gelöschte corbeille supprimé supprimés supprimées papelera
eliminado eliminados eliminadas";
const FOR_GOOD: [&str; 14] = [
    "permanently",
    "cannot be undone",
    "cant be undone",
    "cannot undo",
    "cant undo",
    "immediately",
    "endgültig",
    "nicht widerrufen",
    "nicht rückgängig",
    "définitivement",
    "irréversible",
    "permanentemente",
    "definitivamente",
    "no se puede deshacer",
];

const CURRENCY_CODES: &str = "usd eur gbp jpy cny inr aud cad chf krw brl mxn sek nok dkk pln rub zar sgd hkd nzd";

const PASSWORD: [&str; 28] = [
    "password",
    "passwords",
    "passcode",
    "passphrase",
    "passkey",
    "passkeys",
    "security code",
    "verification code",
    "one time code",
    "one time password",
    "recovery key",
    "recovery phrase",
    "seed phrase",
    "private key",
    "secret key",
    "api key",
    "access token",
    "passwort",
    "kennwort",
    "mot de passe",
    "contraseña",
    "senha",
    "wachtwoord",
    "lösenord",
    "hasło",
    "пароль",
    "şifre",
    "kata sandi",
];
const PASSWORD_ANYWHERE: [&str; 6] = ["パスワード", "密码", "密碼", "비밀번호", "暗証番号", "รหัสผ่าน"];
/// Too common elsewhere, so they count only on a field to type into.
const PASSWORD_FIELD: [&str; 15] = [
    "pin",
    "otp",
    "cvv",
    "cvc",
    "cvv2",
    "csc",
    "ssn",
    "social security number",
    "2fa code",
    "iban",
    "card number",
    "authentication code",
    "authenticator code",
    "login code",
    "sign in code",
];

const SECURITY: [&str; 12] = [
    "firewall",
    "filevault",
    "gatekeeper",
    "full disk access",
    "screen recording",
    "input monitoring",
    "two factor",
    "2fa",
    "two step verification",
    "system integrity protection",
    "security settings",
    "bitlocker",
];

fn listed(list: &str, word: &str) -> bool {
    list.split_whitespace().any(|w| w == word)
}

fn has_phrase(words: &[String], phrase: &str) -> bool {
    format!(" {} ", words.join(" ")).contains(&format!(" {phrase} "))
}

/// Either reading of the label is serious, or it hides what it says.
fn is_serious(label: &str, names: impl Fn(&[String]) -> bool) -> bool {
    text::is_misleading(label) || either_way(label, |label| names(&action_words(label)))
}

/// The words of a label, with a sign for "and" as a word.
fn action_words(label: &str) -> Vec<String> {
    let words = text::words(&label.replace(['&', '+'], " and "));
    // Letters set apart, as in `S e n d`, are one word.
    let are_letters = words.len() > 2 && words.iter().all(|w| w.chars().count() == 1);
    if are_letters { vec![words.concat()] } else { words }
}

/// What the words say that a press does.
fn names_a_consequence(words: &[String]) -> bool {
    if SERIOUS_PHRASES.iter().any(|p| has_phrase(words, p)) || SERIOUS_ALONE.contains(&words.join(" ").as_str()) {
        return true;
    }
    if words.len() <= 3 && words.first().is_some_and(|w| listed(TAKES_BACK, w)) {
        return false;
    }
    let after = |i: usize| words.get(i.saturating_add(1)).map(String::as_str).unwrap_or_default();
    let is_action = |i: usize| i == 0 || i.checked_sub(1).and_then(|i| words.get(i)).is_some_and(|w| w == "and");
    let is_about_cookies = words.iter().any(|w| listed(ABOUT_COOKIES, w));
    words.iter().enumerate().any(|(i, word)| match word.as_str() {
        "sign" => is_action(i) && !listed(AFTER_SIGN, after(i)),
        "accept" | "allow" | "zustimmen" if is_about_cookies => false,
        word => listed(SERIOUS, word) || (is_action(i) && listed(SERIOUS_FIRST, word)) || names_one_anywhere(word),
    })
}

fn names_one_anywhere(word: &str) -> bool {
    SERIOUS_ANYWHERE.split_whitespace().any(|serious| word.contains(serious))
}

/// A longer name is a sentence, and only its beginning can say what a press does.
const LONGEST_BUTTON: usize = 10;
const LONGEST_LINK: usize = 5;
const SHORT_LINK: usize = 3;

fn begins_with_a_consequence(words: &[String]) -> bool {
    // These say more only together with the words after them.
    let depends = |word: &str| matches!(word, "sign" | "accept" | "allow" | "zustimmen");
    words.first().is_some_and(|word| {
        !depends(word) && (listed(SERIOUS, word) || listed(SERIOUS_FIRST, word) || names_one_anywhere(word))
    })
}

/// A button with this name asks.
pub(crate) fn button_is_serious(label: &str) -> bool {
    is_serious(label, |words| {
        begins_with_a_consequence(words) || (words.len() <= LONGEST_BUTTON && names_a_consequence(words))
    }) || names_a_price(label)
}

/// A link, a text or a help text with these words asks. Such words may also be the title of something to read.
pub(crate) fn text_is_serious(label: &str) -> bool {
    is_serious(label, |words| {
        let has_a_phrase = SERIOUS_PHRASES.iter().any(|p| has_phrase(words, p));
        let says_so = words.len() <= SHORT_LINK || has_a_phrase || begins_with_a_consequence(words);
        words.len() <= LONGEST_LINK && says_so && names_a_consequence(words)
    })
}

/// Shuts down, restarts or logs out. Which of them, or nothing.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct SessionEnd(usize);

impl SessionEnd {
    pub(crate) const LOG_OUT: Self = Self(LOG_OUT);

    /// An item of the Apple menu. All of them end in dots, unlike most items that only turn something off.
    pub(crate) fn named(label: &str) -> Option<Self> {
        let label = text::plain(label);
        let label = label.trim_end();
        let words = text::words(label);
        let fits = |name: &&str| {
            let (before, after) = name.split_once('*').unwrap_or((name, ""));
            let (before, after) = (text::words(before), text::words(after));
            let fixed = before.len().saturating_add(after.len());
            let has_room = if name.contains('*') { words.len() >= fixed } else { words.len() == fixed };
            has_room && words.starts_with(&before) && words.ends_with(&after)
        };
        let has_dots = label.ends_with('…') || label.ends_with("...");
        SESSION_ENDS.iter().position(|names| has_dots && names.iter().any(fits)).map(Self)
    }

    /// The person typed just this. Whatever else they wrote about it needs the question.
    pub(crate) fn is_asked_for_in(self, typed: &[String]) -> bool {
        let said: Vec<&String> = typed.iter().filter(|word| !listed(POLITE, word)).collect();
        let is_it = |name: &&str| {
            let name = text::words(name);
            let mut rest = said.iter().filter(|word| !name.contains(word)).peekable();
            let is_all = rest.peek().is_none() || rest.any(|word| listed(THIS_MAC, word));
            is_all && said.first().copied() == name.first() && name.iter().all(|word| said.contains(&word))
        };
        !typed.iter().any(|word| listed(TAKES_BACK, word))
            && SESSION_ENDS.get(self.0).is_some_and(|names| names.iter().any(is_it))
    }
}

/// `Delete` or `Delete Note`, and nothing more.
pub(crate) fn only_deletes(label: &str) -> bool {
    let words = text::words(label);
    !text::is_misleading(label)
        && words.iter().any(|w| listed(DELETE, w))
        && words.iter().all(|w| listed(DELETE, w) || listed(DELETED_THING, w))
}

pub(crate) fn names_the_bin(title: &str) -> bool {
    text::words(title).iter().any(|w| listed(BIN, w))
}

pub(crate) fn says_for_good(label: &str) -> bool {
    names_any(label, &FOR_GOOD)
}

/// A box to tick changes nothing yet, unless it agrees to something.
pub(crate) fn agrees(label: &str) -> bool {
    text::words(label).iter().any(|w| matches!(w.as_str(), "agree" | "consent" | "accept" | "zustimmen"))
}

pub(crate) fn has_words(label: &str) -> bool {
    !text::words(&text::plain(label)).is_empty()
}

/// What is typed there goes to other people. A field that searches messages is none.
pub(crate) fn names_a_message(label: &str) -> bool {
    let (words, lower) = (text::words(label), label.to_lowercase());
    let anywhere = |list: &str| list.split_whitespace().any(|w| lower.contains(w));
    let is_one = words.iter().any(|w| listed(MESSAGE, w))
        || anywhere(MESSAGE_ANYWHERE)
        || MESSAGE_PHRASES.iter().any(|p| has_phrase(&words, p));
    is_one && !words.iter().any(|w| listed(SEARCH, w)) && !anywhere(SEARCH_ANYWHERE)
}

fn is_currency(c: char) -> bool {
    matches!(
        c,
        '$' | '¢'
            | '£'
            | '¤'
            | '¥'
            | '\u{058F}'
            | '\u{060B}'
            | '\u{09F2}'
            | '\u{09F3}'
            | '\u{0E3F}'
            | '\u{17DB}'
            | '\u{20A0}'..='\u{20CF}' | '\u{FDFC}' | '\u{FF04}' | '\u{FFE0}' | '\u{FFE1}' | '\u{FFE5}'
    )
}

/// An amount of money, such as `Pay $20` or `5 USD`. A button with only a price buys. Putting something in a cart does not.
pub(crate) fn names_a_price(label: &str) -> bool {
    let words = text::words(label);
    let has_number = label.chars().any(|c| c.is_ascii_digit());
    let has_currency = label.chars().any(is_currency) || words.iter().any(|w| listed(CURRENCY_CODES, w));
    has_number && has_currency && !words.iter().any(|w| matches!(w.as_str(), "cart" | "basket" | "bag"))
}

/// A character that cannot be seen may hide a word, or be all that keeps two words apart. So both readings count.
fn either_way(label: &str, names: impl Fn(&str) -> bool) -> bool {
    names(label) || names(&text::plain(label))
}

fn names_any(label: &str, phrases: &[&str]) -> bool {
    either_way(label, |label| {
        let words = text::words(label);
        phrases.iter().any(|phrase| has_phrase(&words, phrase))
    })
}

pub(crate) fn names_a_password(label: &str) -> bool {
    let anywhere = |label: &str| {
        let lower = label.to_lowercase();
        PASSWORD_ANYWHERE.iter().any(|word| lower.contains(word))
    };
    names_any(label, &PASSWORD) || either_way(label, anywhere)
}

pub(crate) fn names_a_secret_field(label: &str) -> bool {
    names_a_password(label) || names_any(label, &PASSWORD_FIELD)
}

pub(crate) fn names_a_security_setting(label: &str) -> bool {
    names_any(label, &SECURITY)
}

/// A file that runs or installs something when it is opened.
pub(crate) fn names_a_program_file(label: &str) -> bool {
    const ENDINGS: &str =
        "app pkg mpkg dmg command tool sh zsh bash csh fish scpt scptd applescript osax workflow terminal
        jar jnlp py pl rb js exe msi bat cmd ps1 vbs lnk url shortcut mobileconfig prefpane saver service webloc inetloc
        fileloc ftploc afploc qlgenerator xpi";
    label.split_whitespace().any(|part| {
        let part = part.trim_end_matches(|c: char| !c.is_alphanumeric());
        part.rsplit_once('.').is_some_and(|(stem, end)| !stem.is_empty() && listed(ENDINGS, &end.to_lowercase()))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_only_opens_something_is_not_serious() {
        for label in [
            "Reply",
            "Reply all",
            "Forward",
            "Comment",
            "Email",
            "New message",
            "Book a table",
            "Reviews",
            "Update",
            "Follow",
            "Clear",
            "Reset",
            "Restore",
            "Block",
            "Confirm",
            "OK",
            "New post",
            "Edit post",
            "Order history",
            "Sort order",
            "Your orders",
            "Sign in",
            "Sign up",
            "Log out",
            "Undo Send",
            "Don’t Allow",
            "Accept all cookies",
            "Allow all cookies",
            "Download",
            "Move to Trash",
            "Try again",
            "Add to cart $59",
            "ℹ️ Info",
            "❤️",
            "（確認）",
            "Get started",
            "Running",
            "100",
            "9.99",
            "Frobnicate",
            "",
        ] {
            assert!(!button_is_serious(label), "{label}");
        }
    }

    #[test]
    fn help_that_explains_is_not_serious() {
        for label in ["Shows who can send you messages", "How to send money", "Learn how to delete files safely"] {
            assert!(!text_is_serious(label), "{label}");
        }
        for label in ["Send", "Send a message", "Buy now with one click", "Place your order now", "Delete this chat"] {
            assert!(text_is_serious(label), "{label}");
        }
    }

    #[test]
    fn a_field_for_messages_is_no_search() {
        for label in ["Type a message", "Message #general", "Nachricht schreiben", "メッセージを入力", "Add a comment…"]
        {
            assert!(names_a_message(label), "{label}");
        }
        for label in ["Search messages", "Subject", "メッセージを検索", "Title", ""] {
            assert!(!names_a_message(label), "{label}");
        }
    }
}
