"""What the person said not to do, which steps would do it all the same, and what takes a "no" back.

This is a backstop behind the model. It covers English, reads word by word, and blocks too much rather than
too little: a step that is blocked by mistake costs a question to the person. Only commands count as a "no".
"It isn't saved" and "I haven't sent it" say how things are, and are left to the model.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from .messages import Action
from .rules import CONTROL_WORDS, KEYS, RISKY_VERBS, plain

_VERBS = RISKY_VERBS | frozenset(CONTROL_WORDS)
_IRREGULAR = {"sent": "send", "bought": "buy", "paid": "pay", "shut": "close"}
#: What Return or Space may do in a field or on a button.
_PRESS = frozenset({"send", "submit", "post", "publish", "confirm"})


def _forms(verb: str) -> Iterable[str]:
    stem = verb[:-1] if verb.endswith("e") else verb
    yield from (verb, verb + "s", verb + "es", stem + "ing", stem + "ed")
    yield from (stem + stem[-1] + "ing", stem + stem[-1] + "ed")  # submitting


_BASE = {form: verb for verb in sorted(_VERBS) for form in _forms(verb)} | _IRREGULAR
_ANY_VERB = "|".join(sorted(_VERBS))

_SENTENCE = re.compile(r"([.!?;:\n]+)")
_NO = re.compile(
    r"\b(?:"
    # "I don't agree" and "why don't you" are no commands. "I don't want you to send it" is one.
    r"(?<!why )(?<!i )(?<!we )(?<!they )(?<!you )(?<!who )(?<!that )(?:don't|dont|do not)"
    r"(?! (?:forget|hesitate|worry|wait|stop|be (?:afraid|shy))\b)"
    r"|(?:i|we) (?:don't|dont|do not) (?:want|like|need)"
    r"|(?<!if )you (?:can't|cannot|can not|don't|dont|do not|won't|will not)"
    r"|(?:must|should|may|shall) not|mustn't|shouldn't|not to|never(?! (?:mind|forget|hesitate)\b)"
    r"|without|avoid|refrain from|nothing|nobody|no one|none|needn't|no need (?:to|for)"
    r"|under no (?:circumstances?|conditions?|account)"
    r"|(?:rather|wish|prefer|prefer that) (?:you|we|they|it) (?:didn't|don't|wouldn't|won't)"
    rf"|(?<!is )(?<!'s )(?<!are )(?<!was )(?<!'re )(?<!i'm )(?<!am )(?<!or )not (?=(?:{_ANY_VERB})\b)"
    r"|(?:stop|quit|no) (?=\w+ing\b)"
    r"|(?:wait|hold off|hold on)(?: \w+){0,2} (?:before|on|with)"
    r"|leave (?=(?:\w+ ){1,5}alone\b)"
    r")\b"
)
#: Words that say nothing yet about what is not wanted: "don't, um, just ...".
_EMPTY = frozenset(
    {"um", "uh", "uhm", "er", "erm", "ah", "hmm", "mm", "like", "well", "so", "please", "just", "actually"}
    | {"ever", "even", "you", "know", "i", "mean", "go", "and", "to", "under", "any", "circumstances", "all"}
    | {"on", "at", "in", "with", "account", "this", "that", "the", "a", "an", "way", "or", "me", "us"}
)
#: After one of these comes something else that is wanted.
_TURNS = frozenset({"but", "instead"})
#: The same, but only after a complete thought: "don't close it, just save it", not "what may just delete it".
_SOFT_TURNS = frozenset({"just", "yes", "yeah", "no", "wait", "actually", "sorry"})
_COMPLETE = frozenset(
    {"it", "that", "this", "them", "these", "those", "one", "ones", "yet", "now", "please", "me", "us"}
)
#: After one of these, a plain verb starts a new command: "don't delete this one delete that one". Not after
#: "that", as in "don't press that delete button".
_CLOSED = frozenset({"it", "one", "ones", "them", "worry"})
#: "You don't need to ask, just send it."
_ASKING = frozenset({"ask", "check", "confirm", "wait", "worry", "bother"})
_WANTS = ("want", "like", "need")
_OBJECTS = frozenset({"it", "this", "that", "them", "these", "those", "the", "my"})
#: "Don't let it ...", "don't in this folder ...": the thought is not complete at "it" or at the comma.
_LEADS_ON = frozenset({"let", "make", "have", "allow", "permit", "get", "help", "try"})
_CORRECTION = re.compile(r"\b(?:no|wait|actually|sorry|scratch that|i mean)\b")

_QUESTION = re.compile(
    r"^(?:(?:and|but|so|ok|okay|well|um|uh|hey|oh|yes|no|wait) )*"
    r"(?:why|what|what's|who|who's|whose|when|where|which|how|did|does|is|isn't|are|aren't|was|were|has|have|had"
    r"|am|do(?! (?:it|that|so|this)\b))\b"
)
#: A verb after these is talked about, not asked for.
_ONLY_TALK = re.compile(r"\b(?:before|after|when|whenever|if|unless|until|hate|hated|told|said|wrong)\b")
_DOUBT = re.compile(
    r"\b(?:\w+n't|dont|not|no|never|none|nothing|nobody|cannot|without|avoid|stop|wait|hold|cancel|forget|hate|"
    r"wrong|leave|nope|nah)\b"
)
#: What takes a "no" to one of them back takes it back for all. "Close" is less than "quit".
_ALIKE = (
    frozenset({"delete", "remove", "trash", "erase", "discard"}),
    frozenset({"buy", "pay", "purchase", "order"}),
    frozenset({"post", "publish"}),
    frozenset({"quit", "exit"}),
)
#: The next word on a control does not happen: "Don't Save", "Stop Sharing", "Cancel Order".
_UNDOES = frozenset({"don't", "dont", "not", "never", "without", "stop", "cancel"})
_UNSAVED = re.compile(r"\b(?:don't|dont|do not|without) sav(?:e|ing)\b")
_KEY_NAMES = {"enter": "return", "escape": "esc"}
_AGAIN = re.compile(r"\b(?:again|anyway|once more|repeat|retry)\b")
_BY_THE_WAY = re.compile(r"\b(?:before|after|when|whenever|unless|until)\b")
#: A sentence is a yes only if it says nothing else.
_YES = re.compile(
    r"\b(?:yes|yeah|yep|yup|go ahead|do it|do that|do so|try (?:it |that )?again|you (?:can|may))\b"
)
_AGREES = re.compile(r"\b(?:ok|okay|sure|fine|right|correct|absolutely|definitely|of course)\b")
_YES_WORDS = frozenset(
    {"yes", "yeah", "yep", "yup", "go", "ahead", "do", "it", "that", "so", "this", "try", "again", "you"}
    | {"can", "may", "ok", "okay", "sure", "fine", "right", "correct", "absolutely", "definitely", "of"}
    | {"course", "please", "now", "then", "thanks", "thank", "maximus", "and", "i", "am", "i'm", "um", "uh"}
    | {"oh", "well"}
)
#: "Mail Alice that I am late" asks to send something, although it does not say so.
_ASKS_TO_SEND = re.compile(
    r"^(?:(?:and|then|now|so|ok|okay|yes|please|can you|could you|would you) )*"
    r"(?:mail|email|e-mail|text|message|reply|respond|forward|tell)\b"
)


class How(Enum):
    """What an utterance counts for."""

    OURS = "ours"
    ASIDE = "aside"  # the model took it for side talk. It can refuse something, but allow nothing
    YES = "yes"


@dataclass(frozen=True)
class Said:
    """Something the person said."""

    text: str
    how: How = How.OURS
    about: str = ""  #: The question that was answered with yes.


def _verbs(words: Iterable[str]) -> set[str]:
    return {_BASE[word] for word in words if word in _BASE}


def _wanted(text: str) -> set[str]:
    """The verbs that a clause without a "no" asks for. Only the plain verb does: not "sent" or "sending"."""
    if _QUESTION.search(text):
        return set()
    talk = _ONLY_TALK.search(text)
    asked = text[: talk.start()] if talk and not text.startswith(("if ", "after ", "when ")) else text
    return {word for word in asked.split() if word in _VERBS}


def _ends_here(words: list[str], at: int) -> bool:
    """Whether a comma after this word ends the refusal. Not in a list, and not before it says anything."""
    rest = " ".join(words[at + 1 :])
    ahead = re.split(r"\b(?:but|instead)\b", rest)[0]
    listed = words[at].rstrip(",") in _BASE or bool(re.search(r"\b(?:or|nor)\b", ahead))
    said = [bare for word in words[: at + 1] if (bare := word.rstrip(",")) not in _EMPTY]
    return bool(said) and not listed and words[0] not in ("in", "on", "at", "under", "with", "for", "from")


def _starts_anew(words: list[str], at: int, *, wants: bool) -> bool:
    """Whether a new command starts here, although nobody paused: "I don't need the draft delete it"."""
    if words[at] not in _VERBS or at == 0:
        return False
    if words[at - 1] in _CLOSED or words[at - 1] == "so":  # "nobody answered so send it again"
        return True
    tied = any(
        word in ("to", "or", "and") or word.startswith(("any", "some", "every")) for word in words[:at]
    )
    return wants and at > 1 and not tied and words[at + 1 : at + 2] != [] and words[at + 1] in _OBJECTS


def _refused(rest: str, *, wants: bool = False) -> tuple[set[str], str]:
    """What the words after a "do not" refuse, and what follows the refusal.

    ``wants`` is for "I don't want", "I don't need", which refuse a thing or a step.
    """
    refused: set[str] = set()
    words = rest.split()
    first, before = "", ""
    for at, word in enumerate(words):
        bare = word.rstrip(",")
        leads_on = first in _LEADS_ON
        complete = (before.rstrip(",") in _COMPLETE and not leads_on) or bool(_ASKING & set(words[:at]))
        if first and (bare in _TURNS or before == "alone" or (bare in _SOFT_TURNS and complete)):
            return refused, " ".join(words[at:])
        if first and not leads_on and _starts_anew(words, at, wants=wants):
            return refused, " ".join(words[at:])
        if bare not in _EMPTY:
            refused |= _verbs((bare,)) or (set() if first else {bare})
            first = first or bare
        if word.endswith(",") and _ends_here(words, at) and first not in _LEADS_ON:
            return refused, " ".join(words[at + 1 :])
        before = word
    return refused, ""


def _read(sentence: str, *, question: bool = False) -> tuple[set[str], set[str]]:
    """What one sentence asks for, and what it refuses."""
    text = re.sub(r"[^\w', ]+", " ", sentence.lower().replace("’", "'"))
    text = " ".join(re.sub(r"\s*,[\s,]*", ", ", text).split())
    wanted: set[str] = set()
    refused: set[str] = set()
    question = question or bool(_QUESTION.search(plain(text)))
    while (no := _NO.search(text)) is not None:
        before = text[: no.start()]
        # "Close it, no, don't close it": what came before the correction no longer counts.
        if corrected := list(_CORRECTION.finditer(before)):
            wanted, before = set(), before[corrected[-1].end() :]
        wanted |= _wanted(plain(before))
        rest = text[no.end() :].lstrip(", ")
        following = _NO.search(rest)
        end = following.start() if following else len(rest)
        found, after = _refused(rest[:end], wants=no.group(0).endswith(_WANTS))
        refused |= found
        text = f"{after} {rest[end:]}".strip()
    wanted |= _wanted(plain(text))
    return (set() if question else wanted), refused


def _sentences(text: str) -> list[tuple[str, bool]]:
    """Every sentence, and whether it ends with a question mark."""
    parts = [*_SENTENCE.split(text), ""]
    return [(parts[i], "?" in parts[i + 1]) for i in range(0, len(parts) - 1, 2) if parts[i].strip()]


def named_verbs(text: str) -> set[str]:
    """Every verb of our list in the text, however it is meant."""
    return _verbs(plain(text).split())


def negated_verbs(text: str) -> set[str]:
    """The verbs the person said not to do, such as ``close`` in "don't close that"."""
    return set().union(*(_read(sentence)[1] for sentence, _ in _sentences(text)))


def _taken_back(wanted: Iterable[str]) -> set[str]:
    """Every "no" that is over once the person asks for these."""
    back = set(wanted)
    for alike in _ALIKE:
        back |= alike if back & alike else set()
    return back | ({"close"} if "quit" in back else set())


def offered(question: str) -> set[str]:
    """The verbs that a yes to this question asks for."""
    sentences = _sentences(question)
    asked = [sentence for sentence, is_question in sentences if is_question] or [s for s, _ in sentences][-1:]
    found: set[str] = set()
    for sentence in asked:
        found |= _verbs(_BY_THE_WAY.split(plain(sentence))[0].split()) - _read(sentence)[1]
    return found


def still_refused(said: Iterable[Said], before: Iterable[str] = ()) -> frozenset[str]:
    """The verbs that are refused after all of this. A later sentence can take back an earlier "no"."""
    refused = set(before)
    for one in said:
        if one.how is How.YES:
            refused -= _taken_back(offered(one.about))
        for sentence, question in _sentences(one.text):
            wanted, found = _read(sentence, question=question)
            if one.how is How.ASIDE:
                refused |= found
                continue
            sends = {"send"} if _ASKS_TO_SEND.search(plain(sentence)) else set()
            refused = (refused - sends | found) - _taken_back(wanted)
    return frozenset(refused)


def does(action: Action, *, surely: bool = False) -> set[str]:
    """The verbs in our list that an action may carry out, as far as its label or keys tell.

    Return and Space press whatever has the focus. With ``surely`` they count for nothing.
    """
    if action.draws or action.kind in ("scroll", "open_app"):
        return set()
    if action.keys is not None:
        return _keys_do(action.keys, surely=surely)
    if action.kind == "type":
        return set(_PRESS) if not surely and re.search(r"[\r\n]", action.text or "") else set()
    if action.target is None:
        return set()
    label = plain(action.target.label)
    listed = label.split()
    words = {word for before, word in zip(["", *listed], listed, strict=False) if before not in _UNDOES}
    unsaved = {"close", "discard"} if _UNSAVED.search(label) else set()
    done = {verb for verb, controls in CONTROL_WORDS.items() if words & controls}
    return done | (words & RISKY_VERBS) | unsaved


def _keys_do(keys: tuple[str, ...], *, surely: bool) -> set[str]:
    *held, last = keys
    if last in ("delete", "backspace"):
        return {"delete"}
    if last in ("enter", "space") and not surely:
        return set(_PRESS)
    verb = KEYS.get(keys) or KEYS.get((*(k for k in held if k not in ("shift", "alt")), last))
    return {verb, "close"} if verb == "quit" else {verb} if verb else set()


def forbidden(action: Action, request: str) -> bool:
    """Whether the request says not to do this, and does not ask for it in the same or a later sentence."""
    return bool(does(action) & still_refused([Said(request)]))


def is_yes(words: str, *, asked: bool = False) -> bool:
    """Whether some sentence is a yes and nothing else. "Okay" is one only if the person was ``asked``."""
    for sentence, question in _sentences(words):
        text = plain(sentence)
        agrees = _YES.search(text) or (asked and _AGREES.search(text))
        if agrees and not question and set(text.split()) <= _YES_WORDS:
            return True
    return False


def _names(action: Action) -> set[str]:
    """What the person would call the control, the app or the key."""
    if action.keys is not None:
        return {*action.keys, *(_KEY_NAMES[key] for key in action.keys if key in _KEY_NAMES)}
    label = action.target.label if action.target is not None else action.app or ""
    return {word for word in plain(label).split() if len(word) > 2} - {"the", "and", "for", "with", "your"}


def _is_about(question: str, action: Action) -> bool:
    """Whether a yes to this question is a yes to this step."""
    named = _names(action) & set(plain(question).split())
    return bool(named or does(action) & _taken_back(offered(question)) or _AGAIN.search(plain(question)))


def allows(action: Action, words: str, *, question: str = "", old: bool = False) -> bool:
    """Whether new words of the person take back a "no" to this step.

    They name it, or say yes to a ``question`` about it. A yes to nothing in particular is about what was
    turned down a moment ago, not about an ``old`` step from before that.
    """
    if forbidden(action, words):
        return False
    doubt = any(_DOUBT.search(plain(sentence)) for sentence, _ in _sentences(words))
    meant = _is_about(question, action) if question else not old
    if meant and not doubt and is_yes(words, asked=bool(question)):
        return True
    for sentence, is_question in _sentences(words):
        text = plain(sentence)
        if is_question or _QUESTION.search(text) or _DOUBT.search(text):
            continue
        if does(action) & _taken_back(_wanted(text)) or _names(action) & set(text.split()):
            return True
        if "send" in does(action) and _ASKS_TO_SEND.search(text):
            return True
    return False


def repeats(words: str, *, question: str = "") -> bool:
    """Whether the person wants a step again that may have run already."""
    if any(_DOUBT.search(plain(sentence)) for sentence, _ in _sentences(words)):
        return False
    again = any(_AGAIN.search(plain(s)) and not is_question for s, is_question in _sentences(words))
    return again or (bool(question) and is_yes(words, asked=True) and bool(_AGAIN.search(plain(question))))
