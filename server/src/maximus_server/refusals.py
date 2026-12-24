"""What the person said not to do, and which steps would do it all the same.

This is a backstop behind the model. It covers English, reads word by word, and blocks too much rather than
too little: a step that is blocked by mistake costs a question to the person.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .messages import Action
from .rules import CONTROL_WORDS, KEYS, RISKY_VERBS, plain

_VERBS = RISKY_VERBS | frozenset(CONTROL_WORDS)
_IRREGULAR = {"sent": "send", "bought": "buy", "paid": "pay", "shut": "close"}
#: What Return may do in a field or on a button.
_RETURN = frozenset({"send", "submit", "post", "publish"})


def _forms(verb: str) -> Iterable[str]:
    stem = verb[:-1] if verb.endswith("e") else verb
    yield from (verb, verb + "s", verb + "es", stem + "ing", stem + "ed")
    yield from (stem + stem[-1] + "ing", stem + stem[-1] + "ed")  # submitting


_BASE = {form: verb for verb in sorted(_VERBS) for form in _forms(verb)} | _IRREGULAR

_SENTENCE = re.compile(r"[.!?;:\n]+")
_NO = re.compile(
    # "Don't forget to send it" asks for it.
    r"\b(?!(?:don't|dont|do not|never) (?:forget|hesitate)\b)(?!never mind\b)"
    r"(?:\w+n't\b|dont\b|not\b|never\b|cannot\b|without\b|avoid\b|refrain from\b|"
    r"(?:stop|quit|no) (?=\w+ing\b))"
)
#: Words that say nothing about what is not wanted yet: "don't, um, just ...".
_EMPTY = frozenset(
    {"um", "uh", "uhm", "er", "erm", "ah", "hmm", "mm", "like", "well", "so", "please", "just", "actually"}
    | {"ever", "even", "you", "know", "i", "mean", "go", "and", "to", "under", "any", "circumstances"}
    | {"at", "all"}
)
#: What follows one of these is a new thought, unless nothing was refused yet.
_TURNS = frozenset({"but", "just", "instead", "yes", "yeah", "no", "wait", "actually", "sorry"})
_CORRECTION = re.compile(r"\b(?:no|wait|actually|sorry|scratch that|i mean)\b")
_YES = re.compile(r"\b(?:yes|yeah|yep|sure|ok|okay|go ahead|do it|try (?:it )?again|allow)\b")


def _verbs(words: Iterable[str]) -> set[str]:
    return {_BASE[word] for word in words if word in _BASE}


def _refused(rest: str) -> tuple[set[str], str]:
    """What the words after a "do not" refuse, and what follows the refusal."""
    refused: set[str] = set()
    first, only_risky = True, True  # "don't send, share or delete it" is one list
    words = rest.split()
    for at, word in enumerate(words):
        bare = word.rstrip(",")
        if bare in _TURNS and not first:
            return refused, " ".join(words[at:])
        if bare not in _EMPTY and bare != "or":
            refused |= _verbs((bare,)) or ({bare} if first else set())
            first, only_risky = False, only_risky and bare in _BASE
        if word.endswith(",") and not first and not only_risky:
            return refused, " ".join(words[at + 1 :])
    return refused, ""


def _read(sentence: str) -> tuple[set[str], set[str]]:
    """What one sentence asks for, and what it refuses."""
    text = re.sub(r"[^\w', ]+", " ", sentence.lower().replace("’", "'"))
    text = " ".join(re.sub(r"\s*,[\s,]*", ", ", text).split())
    wanted: set[str] = set()
    refused: set[str] = set()
    while (no := _NO.search(text)) is not None:
        before = text[: no.start()]
        # "Close it, no, don't close it": what came before the correction no longer counts.
        if corrected := list(_CORRECTION.finditer(before)):
            wanted, before = set(), before[corrected[-1].end() :]
        wanted |= _verbs(plain(before).split())
        rest = text[no.end() :].lstrip(", ")
        following = _NO.search(rest)
        end = following.start() if following else len(rest)
        found, after = _refused(rest[:end])
        refused |= found
        text = f"{after} {rest[end:]}".strip()
    return wanted | _verbs(plain(text).split()), refused


def negated_verbs(text: str) -> set[str]:
    """The verbs the person said not to do, such as ``close`` in "don't close that"."""
    return set().union(*(_read(sentence)[1] for sentence in _SENTENCE.split(text)))


def _still_refused(request: str) -> set[str]:
    """Sentence by sentence, because a later one can take back an earlier one."""
    refused: set[str] = set()
    for sentence in _SENTENCE.split(request):
        wanted, found = _read(sentence)
        refused = (refused | found) - wanted
    return refused


def does(action: Action) -> set[str]:
    """The verbs in our list that an action may carry out, as far as its label or keys tell."""
    if action.draws or action.kind in ("scroll", "open_app"):
        return set()
    if action.keys is not None:
        verb = KEYS.get(action.keys)
        return {verb} if verb else set(_RETURN) if action.keys[-1] == "enter" else set()
    if action.kind == "type":
        return set(_RETURN) if re.search(r"[\r\n]", action.text or "") else set()
    if action.target is None:
        return set()
    words = set(plain(action.target.label).split())
    return {verb for verb, controls in CONTROL_WORDS.items() if words & controls} | (words & RISKY_VERBS)


def forbidden(action: Action, request: str) -> bool:
    """Whether the request says not to do this, and does not ask for it in the same or a later sentence."""
    return bool(does(action) & _still_refused(request))


def allows(action: Action, words: str) -> bool:
    """Whether new words of the person take back a "no" to this step: they say yes, or name it again."""
    if forbidden(action, words):
        return False
    said = set(plain(words).split())
    label = action.target.label if action.target is not None else action.app or ""
    names = {word for word in plain(label).split() if len(word) > 2}
    return bool(_YES.search(plain(words)) or does(action) & _verbs(said) or names & said)
