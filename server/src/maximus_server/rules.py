"""Quick rules about words and actions that must hold whatever the model says.

They cover English. They can only hold an action back; they never cause one. The rules that keep the
person safe are on the device, not here.
"""

from __future__ import annotations

import re

from .messages import Action

#: Verb -> words on a control that carry it out.
_CONTROL_WORDS: dict[str, frozenset[str]] = {
    "close": frozenset({"close"}),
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
}

_KEYS: dict[tuple[str, ...], str] = {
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
_NEGATION = re.compile(
    _NO_WORDS + r"\b"
    r"(?: (?:ever|even|you|just|actually|go and))*(?: ([a-z]+))?"
)
_CORRECTION = re.compile(r"\b(?:no|wait|actually|sorry|scratch that|i mean)\b")
_IRREGULAR = {"closing": "close", "deleting": "delete", "removing": "remove", "saving": "save"} | {
    "sharing": "share", "erasing": "erase", "purchasing": "purchase", "quitting": "quit",
    "submitting": "submit",
}  # fmt: skip


def plain(text: str) -> str:
    """Lower case, with one kind of apostrophe and without other punctuation."""
    text = text.lower().replace("’", "'")
    return " ".join(re.sub(r"[^\w' ]+", " ", text).split())


def _base(verb: str) -> str:
    if verb in _IRREGULAR:
        return _IRREGULAR[verb]
    return verb[:-3] if verb.endswith("ing") and len(verb) > 5 else verb


def negated_verbs(text: str) -> set[str]:
    """The verbs the person said not to do, such as ``close`` in "don't close that"."""
    return {_base(m.group(1)) for m in _NEGATION.finditer(plain(text)) if m.group(1)}


def has_negation(text: str) -> bool:
    """Whether the words hold a "don't" of any kind."""
    return _NEGATION.search(plain(text)) is not None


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


def _does(action: Action) -> set[str]:
    """The verbs in our list that an action would carry out, as far as its label or keys tell."""
    if action.draws or action.kind in ("scroll", "open_app"):
        return set()
    if action.keys is not None:
        verb = _KEYS.get(action.keys)
        return {verb} if verb else set()
    if action.target is None or action.kind == "type":
        return set()
    words = set(plain(action.target.label).split())
    return {verb for verb, controls in _CONTROL_WORDS.items() if words & controls} | (words & RISKY_VERBS)


def forbidden(action: Action, request: str) -> bool:
    """Whether the request says not to do this, and says nowhere that it should be done."""
    blocked = negated_verbs(request)
    if not blocked:
        return False
    said = plain(request)
    last = max(m.start() for m in _NEGATION.finditer(said))
    # "Close it. No, don't close it": what came before the correction no longer counts.
    since = max((m.end() for m in _CORRECTION.finditer(said, 0, last)), default=0)
    wanted = {_base(w) for w in _NEGATION.sub(" ", said[since:]).split()}
    return bool(_does(action) & (blocked - wanted))


def needs_finished_speech(action: Action) -> bool:
    """Whether an action is of a kind that must not start from half a sentence."""
    if action.keys is not None:
        # Return and space press whatever has the focus, which may be "Send".
        return action.keys[-1] in ("enter", "space") or _KEYS.get(action.keys) in RISKY_VERBS
    if action.kind == "type" and re.search(r"[\r\n]", action.text or ""):
        return True  # in many fields a new line sends the text
    if action.target is None or action.draws or action.kind in ("scroll", "type"):
        return False
    return bool(set(plain(action.target.label).split()) & _RISKY_CONTROLS)
