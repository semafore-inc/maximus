//! Word lists for judging a control by its label.
//!
//! Buttons are allowed only when every word is known to be harmless, so an unknown word or language asks. Links, rows
//! and other content can say anything, so they ask only when a word warns. Adding a word to `HARMLESS` loosens a
//! safety rule: do it only when no button with that word sends, buys, shares, installs, runs or permanently deletes.

use crate::text;

/// Any of these makes a control consequential.
const WARNING: &str = "
send sends sending resend submit submits post posts posting publish publishes republish reply replies forward tweet
retweet repost comment broadcast announce email mail message notify call dial join facetime rsvp
buy purchase pay pays paying payment order reorder checkout subscribe unsubscribe subscription donate tip bid rent
book reserve reservation transfer withdraw deposit invest trade sell redeem refund charge invoice renew upgrade
delete deletes deleting remove removes erase erases trash bin discard wipe destroy purge empty shred clear reset
revert restore overwrite replace expunge deactivate terminate cancelation unfriend unfollow block
share shares sharing shared invite invites upload uploads attach airdrop collaborate sync backup export
install installs uninstall reinstall update download downloads run execute launch deploy release merge push commit
build enable disable activate unlock authorize authorise authenticate grant revoke permit allow deny trust approve
approves accept accepts agree agrees consent confirm confirms acknowledge decline reject sign signature
follow like vote rate review apply register enroll enrol signup login logout signin signout logoff
shutdown restart reboot eject format unmount print fax
senden absenden kaufen bestellen bezahlen löschen entfernen teilen installieren bestätigen zustimmen erlauben
veröffentlichen antworten überweisen abonnieren hochladen akzeptieren einladen
envoyer acheter commander payer supprimer effacer partager installer confirmer accepter autoriser publier répondre
virement télécharger inviter abonner
enviar comprar pagar pedir eliminar borrar compartir instalar confirmar aceptar permitir publicar responder
transferir suscribirse invitar subir
excluir apagar compartilhar aceitar partilhar assinar convidar
invia inviare acquista acquistare compra paga ordina elimina cancella condividi installa conferma accetta consenti
pubblica rispondi trasferisci
verzenden versturen kopen betalen bestellen verwijderen delen installeren bevestigen accepteren toestaan plaatsen
skicka köp betala radera ta dela installera bekräfta godkänn slet
wyślij kup zapłać usuń udostępnij zainstaluj potwierdź akceptuj zamów
gönder satın öde sil paylaş yükle onayla kabul
отправить отправка купить оплатить заказать удалить поделиться установить подтвердить принять разрешить
опубликовать ответить перевести
надіслати купити видалити поділитися встановити підтвердити
إرسال شراء دفع حذف مشاركة تثبيت تأكيد موافق قبول נשלח שלח קנה מחק שתף התקן אישור
भेजें खरीदें हटाएं साझा भुगतान पुष्टि gửi mua xóa kirim beli bayar hapus bagikan
";

/// Languages without spaces between words. Matched anywhere in the label.
const WARNING_ANYWHERE: &str = "
送信 送る 購入 注文 支払 削除 共有 インストール 確認 承認 許可 同意 投稿 公開 返信 发送 發送 购买 購買 支付 付款 下单 删除 刪除
分享 共享 安装 安裝 确认 確認 同意 允许 允許 发布 發布 提交 回复 回覆 转账 轉帳 보내기 전송 구매 결제 주문 삭제 공유 설치 확인
승인 허용 동의 게시 답장 ส่ง ซื้อ ลบ แชร์ ชำระ ยืนยัน
";

/// Warn only as phrases.
const WARNING_PHRASES: [&str; 15] = [
    "dont save",
    "do not save",
    "turn off",
    "turn on",
    "log in",
    "log out",
    "log off",
    "shut down",
    "check out",
    "move to bin",
    "sign up",
    "opt in",
    "one click",
    "place bid",
    "top up",
];

/// Say nothing about what happens next when they are the whole label.
const UNCLEAR: &str = "ok okay yes no continue proceed finish done go start begin got it understood
weiter ja oui sí si continuer continuar continua fortfahren да далее продолжить はい 次へ 是 确定 確定 예";

/// These say what happens only together with a word for the thing, as in `Add chart`. Alone they may pick a file to upload
/// or a person to share with.
const VERBS: &str = "open add select insert edit";
const FILLERS: &str =
    "a an and as at by for from in into of on or per the to up down all none this that your my more less with";

const CURRENCY_CODES: &str = "usd eur gbp jpy cny inr aud cad chf krw brl mxn sek nok dkk pln try rub zar sgd hkd nzd";

/// Every word must be here before a button, switch or menu item runs without asking.
const HARMLESS: &str = "
a an and as at by for from in into of on or per the to up down with all none this that your my more less
back next previous prev first last top bottom left right middle center centre centered upper lower
page pages tab tabs window windows view views show hide expand collapse close minimize minimise zoom fit actual
open new search find filter sort refresh scroll browse home menu options option help about preview fullscreen full
screen sidebar toolbar inspector panel pane details detail info information list grid gallery outline
undo redo cut copy paste duplicate select deselect selection save edit insert add rename group ungroup lock align
arrange distribute rotate flip crop resize move bring back backward behind front
bold italic underline underlined strikethrough subscript superscript font fonts text heading title subtitle body
caption paragraph style styles size bigger smaller larger increase decrease indent outdent spacing line lines
bullet bullets bulleted numbered numbering checklist quote highlight color colour colors colours fill border
borders shadow opacity background foreground theme dark light
chart charts bar bars pie column columns area scatter bubble donut doughnut radar stacked clustered percentage
legend axis axes gridlines label labels data series trend trendline value values category categories
table tables row rows cell cells header headers footer footers sheet sheets slide slides layout master template
freeze unmerge wrap sum average count min max minimum maximum currency percent decimal number date time
image images picture pictures photo photos shape shapes rectangle circle oval triangle arrow star polygon
red orange yellow green blue indigo violet purple pink brown black white grey gray teal cyan magenta
play pause mute unmute rewind skip volume brightness speed
calendar day week month year today tomorrow yesterday agenda inbox drafts sent archive folder folders
small medium large extra narrow wide normal default none auto automatic custom
";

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

/// The label names something with a lasting effect, or hides what it says.
pub(crate) fn warns(label: &str) -> bool {
    let words = text::words(label);
    let lower = label.to_lowercase();
    text::is_disguised(label)
        || label.chars().any(is_currency)
        || words.iter().any(|w| listed(CURRENCY_CODES, w))
        || words.iter().any(|w| listed(WARNING, w))
        || WARNING_ANYWHERE.split_whitespace().any(|w| lower.contains(w))
        || WARNING_PHRASES.iter().any(|p| has_phrase(&words, p))
        || (!words.is_empty() && words.iter().all(|w| listed(UNCLEAR, w)))
        || spells_out(&words)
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

/// A number that may be a price, such as `9.99` or a bare `100`. Days, sizes and page numbers are short or named.
fn may_be_a_price(label: &str, words: &[String]) -> bool {
    let is_number = |w: &String| w.chars().all(|c| c.is_ascii_digit());
    let chars: Vec<char> = label.chars().collect();
    let has_fraction =
        chars.windows(3).any(|w| matches!(w, [a, '.' | ',', b] if a.is_ascii_digit() && b.is_ascii_digit()));
    has_fraction || (words.iter().all(is_number) && (words.len() > 1 || words.iter().any(|w| w.len() > 2)))
}

/// Only a verb, with nothing that says what it acts on.
fn is_vague(words: &[String]) -> bool {
    words.iter().any(|w| listed(VERBS, w)) && words.iter().all(|w| listed(VERBS, w) || listed(FILLERS, w))
}

/// Letters set apart, as in `S e n d`.
fn spells_out(words: &[String]) -> bool {
    words.windows(3).any(|w| w.iter().all(|w| w.chars().count() == 1 && w.chars().all(char::is_alphabetic)))
}

/// Every word is known and none of them warns.
pub(crate) fn is_harmless(label: &str) -> bool {
    let words = text::words(label);
    let single_letter = words.len() == 1 && label.trim().chars().count() == 1;
    let known = |w: &String| listed(HARMLESS, w) || w.chars().all(|c| c.is_ascii_digit()) || single_letter;
    let unclear = words.is_empty() || warns(label) || is_vague(&words) || may_be_a_price(label, &words);
    !unclear && words.iter().all(known)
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

fn ending(label: &str) -> Option<String> {
    let (stem, end) = label.trim().rsplit_once('.')?;
    let looks_right = (1..=8).contains(&end.len()) && end.chars().all(|c| c.is_ascii_alphanumeric());
    let named = end.chars().any(|c| c.is_ascii_alphabetic());
    (!stem.is_empty() && looks_right && named).then(|| end.to_lowercase())
}

pub(crate) fn names_a_file(label: &str) -> bool {
    ending(label).is_some()
}

/// A file that only opens to be read or edited.
pub(crate) fn names_a_document(label: &str) -> bool {
    const DOCUMENTS: &str =
        "txt rtf rtfd md pdf doc docx pages xls xlsx csv tsv numbers ppt pptx key odt ods odp epub png
        jpg jpeg gif heic tif tiff bmp webp mov mp4 m4v mp3 m4a wav aiff flac json xml yaml yml log";
    ending(label).is_some_and(|end| listed(DOCUMENTS, &end))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_lists_do_not_contradict_each_other() {
        for word in HARMLESS.split_whitespace() {
            assert!(!warns(word), "{word} is both harmless and a warning");
        }
    }
}
