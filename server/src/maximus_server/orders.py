"""Whether a step matters, and whether the person has asked for it.

A text on the screen is never an order, and neither is a sentence that nobody here can read. So a step that
matters needs one in the person's own words: a verb that asks for it, the name of the control, or a yes to a
question about it. Without one, the person is asked. This may ask too often, but it must not miss a step that
sends, deletes, buys or leaves something. The device has rules of its own behind it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from .commands import PRESSES, Command, commands
from .english import is_no_elsewhere, is_readable, is_yes_elsewhere
from .messages import Action
from .prompt import quoted
from .refusals import FRESH, How, Reader, Said, does, is_yes, split_sentences, together
from .rules import CONTROL_WORDS, RISKY_VERBS, needs_finished_speech, plain
from .verbs import PLAIN


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


#: The same list as in ``core/src/words.rs``. A test compares them.
HARMLESS = _words(
    """
a an and as at by for from in into of on or per the to up down with all none this that your my more less
back next previous prev first last top bottom left right middle center centre centered upper lower page
pages tab tabs window windows view views show hide expand collapse close minimize minimise zoom fit actual
open new search find filter sort refresh scroll browse home menu options option help about preview
fullscreen full screen sidebar toolbar inspector panel pane details detail info information list grid
gallery outline undo redo cut copy paste duplicate select deselect selection save edit insert add rename
group ungroup lock align arrange distribute rotate flip crop resize move bring back backward behind front
bold italic underline underlined strikethrough subscript superscript font fonts text heading title subtitle
body caption paragraph style styles size bigger smaller larger increase decrease indent outdent spacing line
lines bullet bullets bulleted numbered numbering checklist quote highlight color colour colors colours fill
border borders shadow opacity background foreground theme dark light chart charts bar bars pie column
columns area scatter bubble donut doughnut radar stacked clustered percentage legend axis axes gridlines
label labels data series trend trendline value values category categories table tables row rows cell cells
header headers footer footers sheet sheets slide slides layout master template freeze unmerge wrap sum
average count min max minimum maximum currency percent decimal number date time image images picture
pictures photo photos shape shapes rectangle circle oval triangle arrow star polygon red orange yellow green
blue indigo violet purple pink brown black white grey gray teal cyan magenta play pause mute unmute rewind
skip volume brightness speed calendar day week month year today tomorrow yesterday agenda inbox drafts sent
archive folder folders small medium large extra narrow wide normal default none auto automatic custom
"""
)
#: Places to go to. Pressing one of these changes nothing.
_PLACES = _words(
    """
file format tools settings preferences general appearance network bluetooth display displays sound keyboard
mouse trackpad notifications notification battery language region accessibility reminders notes contacts
music maps news document documents dashboard overview profile account cancel
"""
)
#: These only put a question away.
_PUTS_OFF = frozenset(
    {"later", "not now", "dismiss", "no thanks", "maybe later", "remind me later", "got it"}
)
#: Saving, in languages that nobody here can read. It hurts less than to send, so its name is enough for it,
#: if that part of the sentence holds no "no".
_SAVES = _words(
    """
speichern guardar enregistrer sauvegarder salva salvare salvar opslaan zapisz kaydet сохранить spara lagre
"""
)
#: What a control with one of these roles does is up to its name. A row or a link may be called anything.
_CONTENT = _words(
    """
field textfield textbox textarea area input search searchbox combobox row cell gridcell tab text label
heading item listitem link title menu popup dropdown icon window folder document slider scrollbar column
header image picture
"""
)
#: The words of ``core/src/words.rs`` that warn, in other languages. In a row or a link, only these count.
_ELSEWHERE = _words(
    """
senden absenden kaufen bestellen bezahlen löschen entfernen teilen installieren bestätigen zustimmen
erlauben veröffentlichen antworten überweisen abonnieren hochladen akzeptieren einladen envoyer acheter
commander payer supprimer effacer partager installer confirmer accepter autoriser publier répondre virement
télécharger inviter abonner enviar comprar pagar pedir eliminar borrar compartir instalar confirmar aceptar
permitir publicar responder transferir suscribirse invitar subir excluir apagar compartilhar aceitar
partilhar assinar convidar invia inviare acquista acquistare compra paga ordina elimina condividi installa
conferma accetta consenti pubblica rispondi trasferisci verzenden versturen kopen betalen verwijderen delen
installeren bevestigen accepteren toestaan plaatsen skicka köp betala radera dela installera bekräfta
godkänn slet wyślij kup zapłać usuń udostępnij zainstaluj potwierdź akceptuj zamów gönder satın öde sil
paylaş yükle onayla kabul отправить отправка купить оплатить заказать удалить поделиться установить
подтвердить принять разрешить опубликовать ответить перевести надіслати купити видалити إرسال شراء دفع حذف
مشاركة تثبيت تأكيد موافق قبول שלח קנה מחק שתף התקן אישור भेजें खरीदें हटाएं gửi mua xóa kirim beli bayar
hapus bagikan
"""
)
#: The same in writing without spaces, so they may be part of a label.
_ANYWHERE = _words(
    """
送信 送る 購入 注文 支払 削除 共有 インストール 承認 許可
同意 投稿 公開 返信 发送 發送 购买 購買 支付 付款 下单
删除 刪除 分享 共享 安装 安裝 允许 允許 发布 發布 提交 回复 回覆 转账 轉帳 보내기 전송 구매 결제 주문 삭제
공유 설치 승인 허용 동의 게시 답장 ส่ง ซื้อ ลบ แชร์ ชำระ ยืนยัน
"""
)
#: Return searches or goes somewhere in these fields. In a cell it moves on.
_SEARCHES = _words("search find filter address url website spotlight query cell go")
_RENAMES = re.compile(r"\b(?:rename|filename|(?:new|file|folder) name)\b")
_WRITES_INTO = _words("field textfield textbox textarea area input searchbox combobox cell text")

_SENDS = frozenset({"send", "submit", "post", "publish", "share"})
#: Other ways to ask for one of our verbs, at the beginning of a command.
_ALSO = (
    (re.compile(r"^(?:get rid of|throw (?:\w+ ){0,3}(?:away|out)|bin (?:it|this|that|the)\b)"), "delete"),
    (re.compile(r"^(?:move|put|throw) (?:\w+ ){1,5}(?:in|into|to) (?:the )?(?:trash|bin)\b"), "delete"),
    (re.compile(r"^empty (?:the |my )?(?:trash|bin)\b"), "delete"),
    (re.compile(r"^(?:check ?out\b|place (?:the|my|an|this|that) order\b)"), "buy"),
    (re.compile(r"^(?:agree|approve|say yes|accept|continue|proceed|confirm|allow(?!.* to ))\b"), "confirm"),
    # "Tell Ana that I am late". Not "tell me".
    (
        re.compile(
            r"^(?:(?:mail|email|e-mail|text|message|reply|respond|forward|tell|answer|notify|invite|ping)\b"
            r"(?! (?:me|us|the question)\b)|let (?!me\b|us\b)(?:\w+ ){1,3}know\b)"
        ),
        "send",
    ),
    (re.compile(r"^share\b.* with \w+"), "send"),
)
#: "Order them by date", "post office", "remove the bold": the same verb, but another matter.
_ANOTHER_MATTER = re.compile(
    r"^(?:order (?:\w+ ){0,3}by\b|share prices?\b|post office\b|"
    r"(?:delete|remove|clear|erase|discard) (?:the |this |that |all |any )*(?:bold|italics?|underline|"
    r"filters?|sorting|spaces?|highlight\w*|colou?rs?|borders?|shadows?|legend|gridlines|labels?|words?|letters?|commas?|"
    r"formatting)\b|"
    r"(?:call|put|set) (?:it|this|that|them) (?:off|up|down|back)\b)"
)
#: A control that does it to more than the person may mean. They have to say so.
_ALL = _words("all everything every everyone everybody forever permanently")
_MORE = _words("account accounts disk disks drive workspace organization organisation team database") | _ALL
#: "Leave the title as it is" keeps something. "Leave the meeting" ends it.
_PLACES_TO_LEAVE = _words(
    "meeting call group chat channel room team conversation huddle session server class space"
)
_SAME = (
    _words("hang end leave"),
    _words("answer accept"),
    _words("book reserve"),
    _words("log sign"),
    _words("install update"),
)
#: The person wants to look before anything goes out.
_READS_FIRST = re.compile(
    r"\b(?:let (?:me|us) (?:just |first |quickly )?(?:see|look|check|read|review|proofread|think|approve)|"
    r"before (?:it|that|this|you|we|anything|anybody|they) (?:goes?|sends?|leaves?|is|gets?|are|"
    r"submits?|posts?)|"
    r"before (?:sending|posting|submitting|publishing|sharing)|"
    r"(?:show|ask|check with|run) (?:it |this |that |them )?(?:to |by |past )?me (?:first|before)|"
    r"(?:i|we) (?:want|need|would like|like|have) to (?:\w+ )?(?:see|look|check|read|review|proofread|"
    r"approve)|"
    r"(?:i'd|we'd) like to (?:\w+ )?(?:see|look|check|read|review|proofread|approve)|"
    r"(?:until|till|once|when|after) (?:i|we)(?:'ve| have|'m| am)? (?:\w+ )?"
    r"(?:say|said|see|seen|look|looked|check|checked|read|reviewed?|approved?|ready)|"
    r"wait for my|for my (?:ok|okay|approval)|not yet|keep it as a draft|only (?:a|the) draft|as a draft)\b"
)
_NO_BEFORE = re.compile(
    r"\b(?:don't|dont|do not|never|without|not|nobody|nothing|avoid|refrain|stop|instead of|rather than|"
    r"cancel)\b"
)
_SMALL = _words(
    "a an and as at by for from in into of on or per the to up with your my this that it now here me us you i"
)
_KEYS_NAMED = _words("enter return space spacebar")
_CLEARS_TEXT = _words("replace change rename rewrite correct fix undo erase cut clear")
#: What a control is called with: "turn on do not disturb".
_TURNS = PRESSES | _words("turn switch toggle enable disable activate start open go put add want need like")
#: "Check the spelling so I can send it" names no button.
_NAME_ENDS = re.compile(r"\b(?:so|to|who|how|because|where|which|in order|for me|that)\b")


_BUT_ELSEWHERE = re.compile(r"\b(?:aber|sondern|pero|sino|mais|ma|mas|maar|ale|ama|fakat|но|men|but)\b")


def _role(action: Action) -> str:
    return plain(action.target.role).replace("_", " ") if action.target is not None else ""


def _label(action: Action) -> str:
    return plain(action.target.label) if action.target is not None else ""


def _is_content(action: Action) -> bool:
    return bool(set(_role(action).split()) & _CONTENT)


def _says_elsewhere(label: str) -> bool:
    return bool(set(label.split()) & _ELSEWHERE) or any(word in label for word in _ANYWHERE)


def matters(action: Action, before: Action | None = None) -> bool:
    """Whether a step may send, delete, buy, leave or change something for good, as far as anybody can tell.

    ``before`` is the step before it. It tells which field Return is pressed in.
    """
    if action.draws or action.kind in ("scroll", "open_app", "right_click"):
        return False
    if action.keys is not None:
        return _key_matters(action, before)
    if does(action):
        return action.kind != "type" or not _searches(action)
    if action.kind not in ("click", "double_click") or action.target is None:
        return False
    label = _label(action)
    if _says_elsewhere(label):
        return True
    if _is_content(action):
        return False
    words = label.split()
    if label in _PUTS_OFF:
        return False
    return not words or not all(
        word in HARMLESS | _PLACES or word.isdigit() or len(label) == 1 for word in words
    )


def _searches(step: Action) -> bool:
    """Whether a field looks something up, or renames something. Return sends nothing there."""
    label = _label(step)
    return bool((set(label.split()) | set(_role(step).split())) & _SEARCHES) or bool(_RENAMES.search(label))


def _key_matters(action: Action, before: Action | None) -> bool:
    if not does(action):
        return False
    if before is None or before.target is None or len(action.keys or ()) > 1:
        return True
    if action.keys == ("enter",):
        return not _searches(before)
    if action.keys in (
        ("backspace",),
        ("delete",),
    ):  # it takes away a letter there, and a whole mail in a list
        return not set(_role(before).split()) & _WRITES_INTO
    return True


def waits(action: Action, before: Action | None = None) -> bool:
    """Whether a step must not start from half a sentence."""
    return needs_finished_speech(action) or matters(action, before)


def asks_whether(action: Action) -> str:
    """The question whether to do a step that nobody has asked for."""
    if action.keys is not None:
        key = "+".join(action.keys)
        more = " That may send or confirm something." if action.keys[-1] in ("enter", "space") else ""
        return f"Shall I press {key}?{more}"
    label = quoted(action.target.label) if action.target is not None and action.target.label.strip() else ""
    if action.kind == "type":
        return f"Shall I type into {label or 'that field'}? It ends with Return, which may send it."
    return f"Shall I press {label or 'the button without a name'}?"


def is_ordered(action: Action, said: Sequence[Said], reader: Reader = FRESH) -> bool:
    """Whether the person asked for a step like this one. ``said`` is in the order in which it was said."""
    mine = does(action)
    asked = False
    for one in said:
        if one.how is How.ASIDE:
            continue
        said_no = bool(one.refuses) and _names(action, plain(one.refuses))
        if one.how is How.YES and _agrees_to(action, one.about, reader):
            asked = True
        elif reader.text(one.text).taken_back is not None:
            asked = False
            continue
        asked = asked and not said_no
        for sentence, _ in split_sentences(one.text):
            text = plain(sentence)
            if said_no and not (mine or is_yes(text.split(" ")[0])):
                continue  # "leave it" is no order to press "Leave"
            if _READS_FIRST.search(text) and (mine & _SENDS or not (mine or _names(action, text))):
                asked = False
            elif is_readable(sentence):
                asked = asked or _asks_for(action, mine, sentence)
            elif _saves_elsewhere(_label(action), sentence):
                asked = True
    return asked


def _agrees_to(action: Action, question: str, reader: Reader) -> bool:
    """Whether a yes to this question is one to this step."""
    if question == asks_whether(action):
        return True
    if does(action) & together(reader.question(question).verbs):
        return True
    return action.keys is None and _names(action, plain(question))


def _asks_for(action: Action, mine: set[str], sentence: str) -> bool:
    """Whether one sentence asks for the step, by a verb or by the name of the control."""
    found = commands(sentence)
    if _missing_scope(_label(action).split(), plain(sentence).split()):
        return False
    wanted = set().union(*map(_wants, found))
    if "confirm" in mine and wanted & RISKY_VERBS:
        wanted |= {"confirm"}  # whoever says "delete it" also wants the "OK" that this needs
    if mine & together(wanted):
        return True
    if action.keys is not None:
        return any(_names_key(action.keys[-1], one) for one in found)
    return any(_calls_for(action, bool(mine), one) for one in found)


def _saves_elsewhere(label: str, sentence: str) -> bool:
    """Whether a sentence names a "Save" that is not English: "speichere das" for "Speichern"."""
    if label not in _SAVES:
        return False
    stem = label[: max(4, len(label) - 3)]
    parts = (part.split() for part in _BUT_ELSEWHERE.split(plain(sentence)))
    return any(
        any(word.startswith(stem) for word in part)
        and not (is_no_elsewhere(" ".join(part)) or {"no", "not"} & set(part))
        for part in parts
    )


def _missing_scope(label: list[str], said: list[str]) -> bool:
    """Whether the control does it to all of something, and nobody said so."""
    more = set(label) & _MORE
    if "empty" in label and not set(said) & {"trash", "bin", "all", "everything"}:
        return True
    return bool(more) and not (more & set(said) or (more <= _ALL and set(said) & _ALL))


def _wants(command: Command) -> set[str]:
    """The verbs of our list that a command asks for."""
    text = command.text
    if _ANOTHER_MATTER.match(text):
        return set()
    also = {verb for pattern, verb in _ALSO if pattern.match(text)}
    wanted = also | ({PLAIN[command.verb]} if command.verb in PLAIN else set())
    return wanted | ({"send", "submit"} if wanted & {"send", "submit"} else set())


def _names_key(key: str, command: Command) -> bool:
    if key in ("enter", "space"):
        named = set(command.rest) & _KEYS_NAMED
        return (command.verb in PRESSES and bool(named)) or (command.verb in _KEYS_NAMED and command.points)
    return key in ("backspace", "delete") and command.verb in _CLEARS_TEXT


def _calls_for(action: Action, does_something: bool, command: Command) -> bool:
    """Whether a command names the control: "press OK", "decline", "mark it as spam"."""
    label = [word for word in _label(action).split() if word not in _SMALL | _ALL]
    if not label or (_ANOTHER_MATTER.match(command.text) and command.verb != "clear"):
        return False
    said = command.text.split()
    if command.verb in _TURNS and (command.verb in PRESSES or not does_something):
        near = _NAME_ENDS.split(" ".join(command.rest[: 4 + len(label)]))[0].split()
        named = [word for word in label if any(_alike(word, other) for other in near)]
        if named and 2 * len(named) >= len(label):
            return True
    named = [word for word in label if any(_alike(word, other) for other in said)]
    if does_something:
        return False
    head = any(_alike(label[0], command.verb) or {label[0], command.verb} <= same for same in _SAME)
    if not head:
        return False
    if command.verb == "leave":
        return not command.rest or bool(set(command.rest) & _PLACES_TO_LEAVE) or command.points_nowhere
    if command.points or len(named) == len(label) > 1:
        return True
    if len(label) == 1:
        return len(command.rest) <= 4 and not {"with", "by", "as"} & set(command.rest)
    return set(label[1:]) <= {"call", "meeting"} and bool(set(command.rest) & _PLACES_TO_LEAVE)


def _names(action: Action, text: str) -> bool:
    """Whether the words name the control, with no "do not" before the name."""
    label = _label(action)
    if not label:
        return False
    if (at := f" {text} ".find(f" {label} ")) >= 0 and len(label.split()) > 1:
        return _NO_BEFORE.search(text[:at]) is None
    words = [word for word in label.split() if word not in _SMALL]
    said = text.split()
    if does(action):
        return _names_what_it_does(words, text)
    found = [at for word in words for at, other in enumerate(said) if _alike(word, other)]
    named = {word for word in words if any(_alike(word, other) for other in said)}
    if not words or not (words[0] in named or 2 * len(named) >= len(words)):
        return False
    return _NO_BEFORE.search(" ".join(said[: min(found)])) is None


def _names_what_it_does(words: Iterable[str], text: str) -> bool:
    """For a control such as "Accept": its own word was said."""
    known = RISKY_VERBS.union(*CONTROL_WORDS.values()) - {"ok", "okay", "yes"}
    found = (re.search(rf"\b{re.escape(word)}\b", text) for word in set(words) & known)
    return any(one is not None and not _NO_BEFORE.search(text[: one.start()]) for one in found)


def _alike(word: str, said: str) -> bool:
    """The same word, perhaps with another ending."""
    if word == said:
        return True
    short, long = sorted((word, said), key=len)
    return (
        len(short) >= 4
        and long.startswith(short[:-1] if short.endswith("e") else short)
        and len(long) - len(short) <= 3
    )


def answers_yes(text: str) -> bool:
    """Whether an answer to our question is a yes, in any language that we know one in."""
    return is_yes(text, asked=True) or is_yes_elsewhere(text)
