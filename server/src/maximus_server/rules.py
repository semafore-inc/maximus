"""Quick rules about words and actions that must hold whatever the model says.

They cover English. They can only hold an action back; they never cause one. The rules that keep the
person safe are on the device, not here.
"""

from __future__ import annotations

import re
import unicodedata

from .messages import Action
from .once import once

#: Verb -> words on a control that carry it out.
CONTROL_WORDS: dict[str, frozenset[str]] = {
    "close": frozenset({"close", "quit", "exit"}),
    "quit": frozenset({"quit", "exit"}),
    "delete": frozenset({"delete", "trash", "remove", "erase", "discard"}),
    "remove": frozenset({"remove", "delete", "trash"}),
    "send": frozenset({"send"}),
    "share": frozenset({"share"}),
    "save": frozenset({"save"}),
    "buy": frozenset({"buy", "purchase", "order", "pay", "checkout"}),
    "pay": frozenset({"pay", "buy", "purchase", "checkout"}),
    "submit": frozenset({"submit"}),
    "post": frozenset({"post", "publish"}),
    "publish": frozenset({"publish", "post"}),
    "install": frozenset({"install"}),
    "print": frozenset({"print"}),
    "confirm": frozenset({"confirm", "ok", "okay", "yes", "accept", "agree", "continue", "proceed", "allow"}),
}
CONTROL_WORDS |= dict.fromkeys(("trash", "erase", "discard"), CONTROL_WORDS["delete"])
CONTROL_WORDS |= dict.fromkeys(("purchase", "order"), CONTROL_WORDS["buy"])
CONTROL_WORDS |= {"exit": CONTROL_WORDS["quit"]}

KEYS: dict[tuple[str, ...], str] = {
    ("cmd", "w"): "close",
    ("ctrl", "w"): "close",
    ("cmd", "q"): "quit",
    ("alt", "f4"): "quit",
    ("cmd", "enter"): "send",
    ("ctrl", "enter"): "send",
    ("cmd", "shift", "d"): "send",
    ("cmd", "backspace"): "delete",
    ("cmd", "delete"): "delete",
    ("cmd", "shift", "delete"): "delete",
    ("cmd", "s"): "save",
    ("ctrl", "s"): "save",
    ("cmd", "p"): "print",
    ("ctrl", "p"): "print",
}

#: Verbs that never start from unfinished speech.
RISKY_VERBS = frozenset(
    {"close", "quit", "delete", "remove", "send", "share", "buy", "pay", "submit", "post", "publish"}
    | {"install", "erase", "discard", "trash", "order", "purchase", "empty", "cancel", "unsubscribe"}
)
_RISKY_CONTROLS = RISKY_VERBS | {"checkout", "exit"}

_NO_WORDS = r"\b(?:don't|dont|do not|never|without|must not|mustn't|shouldn't|should not|not to)"
_NO = re.compile(_NO_WORDS + r"\b")
#: Words after a "do not" that are not yet what the person does not want.
_FILLERS = frozenset(
    (
        "um",
        "uh",
        "uhm",
        "er",
        "erm",
        "ah",
        "hmm",
        "mm",
        "like",
        "well",
        "so",
        "please",
        "just",
        "actually",
        "ever",
        "even",
        "you",
        "know",
        "i",
        "mean",
        "go",
        "and",
        "to",
        "under",
        "any",
        "circumstances",
        "the",
        "a",
        "an",
        "that",
        "this",
        "these",
        "those",
        "it",
    )
)


_APOSTROPHES = str.maketrans(dict.fromkeys("’‘ʼ´`′＇", "'") | dict.fromkeys("\u200c\u200d\ufe0e\ufe0f\u20e3"))


def _stays(letter: str) -> bool:
    return letter.isalnum() or letter in "_' " or unicodedata.category(letter)[0] == "M"


_NO_LETTER = re.compile(r"(?:(?<=\s)|^)[^\w\s']+")  # a mark needs a letter. Emoji are written with some, too


@once
def plain(text: str) -> str:
    """Lower case, with one kind of apostrophe and without other punctuation.

    Marks above and below letters stay: Hindi, Thai and Arabic write vowels with them.
    """
    if text.isascii():
        return " ".join(re.sub(r"[^\w' ]+", " ", text.lower().replace("`", "'")).split())
    text = unicodedata.normalize("NFC", text.lower()).translate(_APOSTROPHES)
    return " ".join(_NO_LETTER.sub("", "".join(c if _stays(c) else " " for c in text)).split())


def has_negation(text: str) -> bool:
    """Whether the words hold a "don't" of any kind."""
    return _NO.search(plain(text)) is not None


#: Words that may stop, limit or change the work. The list may be too long, but not too short: all it does is
#: make steps wait until the model has read the words.
_LIMITS = re.compile(
    r"\b(?:\w+n't|dont|no|not|nope|nah|never|cannot|without|avoid|refrain|none|nothing|nobody|neither|nor|"
    r"stop\w*|wait|hold|hang|pause|cancel\w*|abort|halt|quit|enough|whoa|woah|freeze|undo|revert|"
    r"forget|nevermind|scratch|leave|skip|ignore|careful|slow|slowly|"
    r"only|just|except|unless|until|till|before|instead|rather|but|not yet|later|"
    r"actually|sorry|w?hoops|oops|wrong|mean|meant|mistake|hate|first|at most|no more than|up to|"
    r"(?:ask|tell|show|check with) me|let me (?:see|look|check|read)|"
    r"second thought|changed? my mind|drop (?:it|that)|hands off|cease|(?:kill|end) it|knock it off|"
    r"let (?:it be|me think)|nuh|negative|"
    r"(?:go|back|take it|take that) (?:back|off)|let go|"
    r"one (?:sec|second|moment|minute)|a (?:sec|second|moment|minute))\b"
)


@once
def limits(text: str) -> tuple[str, ...]:
    """The words in ``text`` that may stop, limit or change the work."""
    return tuple(_LIMITS.findall(plain(text)))


def without_limits(text: str) -> str:
    """The words that are left without those."""
    return " ".join(_LIMITS.sub(" ", plain(text)).split())


def may_limit(text: str) -> bool:
    """Whether steps have to wait until the model has read these words."""
    return bool(limits(text))


#: What follows these is what the person does not want.
_UNWANTED = re.compile(
    _NO_WORDS
    + r"\b|\b(?:\w+n't|cannot|nobody|no one|avoid|refrain|cease)\b"
    + r"|(?<!\bthe )(?<!\ba )\b(?:stop|quit \w+ing)\b"
)


def wanted(text: str) -> str:
    """The words before the first "do not", "stop" or the like. Those after it say what not to do."""
    return _UNWANTED.split(plain(text), maxsplit=1)[0].strip()


def open_negation(text: str) -> str:
    """A "do not" near the end, whose verb was not said yet ("do not, um"), or an empty text."""
    words = plain(text)
    starts = [found.start() for found in _NO.finditer(words)]
    if not starts:
        return ""
    no = _NO.match(words, starts[-1])
    if no is None or not set(words[no.end() :].split()) <= _FILLERS:
        return ""
    return no.group(0)


def needs_finished_speech(action: Action) -> bool:
    """Whether a step may send, delete or end something, going by English words.

    This only counts for a step that comes twice. What may start early is in ``harmless.py``.
    """
    if action.keys is not None:
        # Return and space press whatever has the focus, which may be "Send".
        return action.keys[-1] in ("enter", "space") or KEYS.get(action.keys) in RISKY_VERBS
    if action.kind == "type" and re.search(r"[\r\n]", action.text or ""):
        return True  # in many fields a new line sends the text
    if action.target is None or action.draws or action.kind in ("scroll", "type"):
        return False
    return bool(set(plain(action.target.label).split()) & _RISKY_CONTROLS)
