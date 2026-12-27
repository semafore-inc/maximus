"""What the person said not to do, which steps would do it all the same, and what takes a "no" back.

This is a backstop behind the model. It covers English, reads word by word, and blocks too much rather than
too little: a step that is blocked by mistake costs a question to the person. Only commands count as a "no".
"It isn't saved" and "I haven't sent it" say how things are, and are left to the model.

Where the words do not settle whether a verb is refused or wanted, it is marked with ``?``. Such a step is
held once, for the model to decide.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum

from .clauses import Clause
from .messages import Action
from .phrases import is_for_somebody_else, may_be_wanted, spell_out, starts_after_a_pause
from .rules import CONTROL_WORDS, KEYS, RISKY_VERBS, plain
from .verbs import BASE, PLAIN, VERBS, verbs

#: What Return or Space may do in a field or on a button.
_PRESS = frozenset({"send", "submit", "post", "publish", "confirm"})

_ANY_VERB = "|".join(sorted(VERBS))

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
    r"|neither|let's not|let us not"
    r"|(?:we're|we are|i'm|i am) not (?=(?:send|delet|remov|buy|pay|order|book|shar|post|publish)ing\b)"
    r"|(?:we're|we are|i'm|i am) not (?=(?:submitt|reply|sav|clos|print|click|press)ing\b)"
    r"|under no (?:circumstances?|conditions?|account|pretext)|on no (?:account|condition)|by no means"
    r"|in no (?:case|way|event|circumstances?|situation)|at no (?:point|time|stage)|for no reason"
    r"|not (?:a single|one|any(?! ?more))"
    r"|(?:rather|wish|prefer|prefer that|(?:prefer it|like it|appreciate it|happy|happier|glad|better|best"
    r"|nice|great|good|grateful) if)"
    r" (?:you|we|they|it) (?:didn't|did not|don't|do not|wouldn't|would not|won't)"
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
_LISTS = frozenset({"or", "nor"})
#: The same, but only after a complete thought: "don't close it, just save it", not "what may just delete it".
_SOFT_TURNS = frozenset({"just", "yes", "yeah", "no", "wait", "actually", "sorry"})
_COMPLETE = frozenset(
    {"it", "that", "this", "them", "these", "those", "one", "ones", "yet", "now", "please", "me", "us"}
)
#: After one of these, a plain verb starts a new command: "don't delete this one delete that one". Not after
#: "that", as in "don't press that delete button".
_CLOSED = frozenset({"it", "one", "ones", "them", "worry"})
#: "Don't avoid sending it" asks for it.
_DOUBLE = frozenset({"avoid", "refrain from", "stop", "quit"})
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
#: Other names for a key, or for what keys do. The person says "undo it", not "command Z".
_KEY_NAMES = {
    ("enter",): "return",
    ("esc",): "escape",
    ("backspace",): "delete",
    ("cmd", "z"): "undo",
    ("cmd", "shift", "z"): "redo",
    ("cmd", "b"): "bold",
    ("cmd", "i"): "italic",
    ("cmd", "u"): "underline",
    ("cmd", "c"): "copy",
    ("cmd", "v"): "paste",
    ("cmd", "x"): "cut",
    ("cmd", "a"): "select",
    ("cmd", "f"): "find",
    ("cmd", "n"): "new",
    ("cmd", "o"): "open",
    ("cmd", "r"): "reload",
}
#: "Don't press enter", "don't click the blue button" name what must not be used.
_USES = frozenset({"press", "click", "hit", "push", "tap", "touch", "use", "select", "choose", "pick"})
_KINDS = frozenset(
    {"button", "key", "link", "icon", "field", "menu", "tab", "one", "on", "yet", "now", "it", "to"}
)
_NO_NAME = _EMPTY | _KINDS
#: Later work may need these for something else.
_EVERYDAY = frozenset({"enter", "return", "space", "esc", "escape", "ok", "okay", "yes", "continue", "next"})
#: Before the name of a control in a noun phrase: "the X", "click go", "into the To field".
_BEFORE_A_NAME = r"(?:the|click|press|hit|tap|push|into|in|button|field|key)"
_WRITES = frozenset({"reply", "respond", "forward", "email", "mail", "message"})
#: At its end, these take back all that was asked for: "send it to Bob, no, don't".
_ALL_BACK = tuple(
    tuple(words.split())
    for words in (
        *("don't", "dont", "do not", "don't do it", "don't do that", "do not do it", "do not do that"),
        *("stop", "stop it", "stop that", "never mind", "nevermind", "forget it", "forget that", "cancel"),
        *("cancel it", "cancel that", "forget about it", "leave it", "drop it", "never mind that"),
        *("don't bother", "stop right there", "cancel the request", "that's enough", "actually no", "oh no"),
    )
)
#: But not after one of these: "and then stop", "press stop", "I don't".
_NOT_ALL_BACK = frozenset(
    {"then", "and", "don't", "dont", "not", "never", "to", "press", "click", "hit", "push", "the", "says"}
    | {"or", "i", "you", "we", "they", "why", "if", "a"}
)
_POLITE = frozenset(
    {"please", "ok", "okay", "now", "maximus", "thanks", "just", "um", "uh", "oh", "yet", "then"}
)
_WHY_NOT = re.compile(r"\b(?:no (?:problem|worries)|why not)\b")
_AGAIN = re.compile(r"\b(?:again|anyway|once more|repeat|retry)\b")
_BY_THE_WAY = re.compile(r"\b(?:before|after|when|whenever|unless|until)\b")
#: A sentence is a yes only if it says nothing else.
_YES = re.compile(
    r"\b(?:yes|yeah|yep|yup|go ahead|do it|do that|do so|try (?:it |that )?again|you (?:can|may))\b"
)
#: Without any other word, "again" is about the step before. With one, it may be about something else.
_NOTHING_NAMED = frozenset(
    {"again", "anyway", "once", "more", "repeat", "retry", "try", "do", "go", "ahead", "it", "that", "this"}
    | {"should", "shall", "can", "may", "could", "i", "we", "you", "me", "want", "like", "would", "to", "the"}
    | {
        "a",
        "an",
        "step",
        "same",
        "thing",
        "just",
        "now",
        "then",
        "please",
        "yes",
        "yeah",
        "yep",
        "ok",
        "okay",
    }
    | {"sure", "or", "and", "so", "on", "with", "one", "time", "still", "press", "click", "um", "uh"}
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
    refuses: str = ""  #: The question that was answered with no.


def _wanted(text: str) -> set[str]:
    """The verbs that a clause without a "no" asks for. Only the plain verb does: not "sent" or "sending"."""
    if _QUESTION.search(text):
        return set()
    talk = _ONLY_TALK.search(text)
    asked = text[: talk.start()] if talk and not text.startswith(("if ", "after ", "when ")) else text
    return {PLAIN[word] for word in asked.split() if word in PLAIN}


def _ends_here(clause: Clause, at: int) -> bool:
    """Whether a comma after this word ends the refusal. Not in a list."""
    turn = clause.next_place(_TURNS, at + 1)
    listed = clause.bare[at] in BASE or clause.next_place(_LISTS, at + 1) < turn
    return not listed and clause.words[0] not in ("in", "on", "at", "under", "with", "for", "from")


def _starts_anew(clause: Clause, at: int, *, wants: bool, tied: bool) -> bool:
    """Whether a new command starts here, although nobody paused: "I don't need the draft delete it"."""
    words = clause.words
    if words[at] not in PLAIN or at == 0:
        return False
    if words[at - 1] in _CLOSED or words[at - 1] == "so":  # "nobody answered so send it again"
        return True
    return wants and at > 1 and not tied and words[at + 1 : at + 2] != () and words[at + 1] in _OBJECTS


def _refused(rest: str, no: str) -> tuple[set[str], str]:
    """What the words after a "do not" refuse, and what follows the refusal.

    "I don't want" and "I don't need" refuse a thing or a step.
    """
    wants = no.endswith(_WANTS)
    refused: set[str] = set()
    unsure: set[str] = set()
    named: list[str] = []
    clause = Clause(rest)
    first, before = "", ""
    asking = tied = False  # whether there was such a word so far

    def result(at: int) -> tuple[set[str], str]:
        control = {f"@{' '.join(named)}"} if first in _USES and named else set()
        writes = {"send"} if first in _WRITES else set()
        after = " ".join(clause.words[at:])
        return (refused - unsure) | {f"?{verb}" for verb in unsure} | control | writes, after

    for at, (word, bare) in enumerate(zip(clause.words, clause.bare, strict=True)):
        leads_on = first in _LEADS_ON
        complete = (before.rstrip(",") in _COMPLETE and not leads_on) or asking
        if first and (bare in _TURNS or before == "alone" or (bare in _SOFT_TURNS and complete)):
            return result(at)
        if first and not leads_on and _starts_anew(clause, at, wants=wants, tied=tied):
            return result(at)
        found = verbs((bare,))
        again = bool(found & refused)
        if (
            found
            and first
            and may_be_wanted(no, clause, at, uses=first in _USES, leads_on=leads_on, again=again)
        ):
            unsure |= found
        elif first in _USES and not unsure and bare not in _NO_NAME:
            named.append(bare)
        if bare not in _EMPTY:
            refused |= found or (set() if first else {bare})
            first = first or bare
        if first and word.endswith(",") and first not in _LEADS_ON and _ends_here(clause, at):
            return result(at + 1)
        before = word
        asking = asking or word in _ASKING
        tied = tied or word in ("to", "or", "and") or word.startswith(("any", "some", "every"))
    return result(len(clause.words))


def _read(sentence: str, *, question: bool = False) -> tuple[set[str], set[str]]:
    """What one sentence asks for, and what it refuses."""
    text = " ".join(re.sub(r"[^\w', ]+", " ", sentence.lower().replace("’", "'")).split())
    text = spell_out(" ".join(re.sub(r"\s*,[\s,]*", ", ", text).split()))
    wanted: set[str] = set()
    refused: set[str] = set()
    just_said_no = False
    inside = False  # an earlier "no" goes on: "don't quit without saving"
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
        found, after = _refused(rest[:end], no.group(0))
        unclear = (
            (inside and no.group(0) == "without" and not before.strip())
            or (just_said_no and no.group(0) in _DOUBLE and not before.strip())
            or is_for_somebody_else(text[: no.end()])
            or starts_after_a_pause(no.group(0), text[no.end() :])
        )
        refused |= {f"?{one}" if unclear and one in VERBS else one for one in found}
        just_said_no = not rest[:end].strip()
        inside = not after and following is not None and not rest[:end].rstrip().endswith(",")
        text = f"{after} {rest[end:]}".strip()
    wanted |= _wanted(plain(text))
    return (set() if question else wanted), refused


def _sentences(text: str) -> list[tuple[str, bool]]:
    """Every sentence, and whether it ends with a question mark."""
    parts = [*_SENTENCE.split(text), ""]
    return [(parts[i], "?" in parts[i + 1]) for i in range(0, len(parts) - 1, 2) if parts[i].strip()]


def named_verbs(text: str) -> set[str]:
    """Every verb of our list in the text, however it is meant."""
    return verbs(plain(text).split())


def _without(refused: Iterable[str], back: Iterable[str]) -> set[str]:
    """What stays refused, surely or perhaps, once these verbs are asked for."""
    over = set(back)
    return {one for one in refused if one.removeprefix("?") not in over}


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
        refused = _read(sentence)[1]
        found |= _without(verbs(_BY_THE_WAY.split(plain(sentence))[0].split()), refused)
    return found


def offer(question: str) -> Offer:
    """Reads a question."""
    return Offer(frozenset(offered(question)), frozenset(plain(question).split()))


def _before_the_end(text: str) -> str | None:
    """What comes before a "don't" or a "stop" that takes all of it back. ``None`` without such an end."""
    words = plain(text).split()
    while words and words[-1] in _POLITE:
        words.pop()
    ends = [end for end in _ALL_BACK if tuple(words[-len(end) :]) == end]
    if not ends:
        return None
    before = words[: -max(map(len, ends))]
    if before and before[-1] in _NOT_ALL_BACK:
        return None
    while before and before[-1] in _POLITE | {"no", "wait", "actually"}:
        before.pop()
    return " ".join(before)


def is_no(words: str) -> bool:
    """Whether an answer to a question may be a no. "No, send it" is one too, and then asks for it."""
    return bool(_DOUBT.search(plain(words))) and not _WHY_NOT.search(plain(words))


@dataclass(frozen=True)
class _Sentence:
    """What one sentence asks for and refuses."""

    wanted: frozenset[str]
    refused: frozenset[str]
    sends: bool  #: "forward it to Bob"
    words: frozenset[str]


@dataclass(frozen=True)
class Meaning:
    """What a text says about our verbs. Every text is read only once for that."""

    sentences: tuple[_Sentence, ...]
    taken_back: frozenset[str] | None  #: what it asked for before a "don't" at its end took all of that back


@dataclass(frozen=True)
class Offer:
    """What a yes to a question asks for, and the words of the question."""

    verbs: frozenset[str]
    words: frozenset[str]


@dataclass(frozen=True)
class Reader:
    """How texts are read. A session reads each of them only once, see ``noes.py``."""

    text: Callable[[str], Meaning]
    question: Callable[[str], Offer]


def understand(text: str) -> Meaning:
    """Reads a text."""
    sentences = []
    for sentence, question in _sentences(text):
        wanted, refused = _read(sentence, question=question)
        said = plain(sentence)
        sends = _ASKS_TO_SEND.search(said) is not None
        sentences.append(_Sentence(frozenset(wanted), frozenset(refused), sends, frozenset(said.split())))
    before = _before_the_end(text)
    taken = (
        None
        if before is None
        else frozenset().union(*(_read(one, question=question)[0] for one, question in _sentences(before)))
    )
    return Meaning(tuple(sentences), taken)


FRESH = Reader(understand, offer)


def _named_again(refused: Iterable[str], words: frozenset[str]) -> set[str]:
    """The controls and keys that were refused by name, and that these words name."""
    return {one for one in refused if one.startswith("@") and set(one[1:].split()) <= words}


def _read_all(
    said: Iterable[Said], before: Iterable[str], reader: Reader = FRESH
) -> tuple[set[str], set[str]]:
    """What is refused after all of this, and what was asked for."""
    refused, asked = set(before), set[str]()
    for one in said:
        if one.how is How.YES:
            question = reader.question(one.about)
            back = _taken_back(question.verbs)
            refused = _without(refused, back | _named_again(refused, question.words))
            asked |= question.verbs
        text = reader.text(one.text)
        if one.refuses:
            chosen = frozenset[str]().union(*(sentence.wanted for sentence in text.sentences))
            refused |= reader.question(one.refuses).verbs - chosen  # "cancel", after "Save it or cancel?"
        for sentence in text.sentences:
            found = sentence.refused
            if one.how is How.ASIDE:
                refused |= found
                continue
            sends = {"send"} if sentence.sends else set[str]()
            again = set[str]() if found else _named_again(refused, sentence.words)
            refused = _without(_without(refused, sends | again) | found, _taken_back(sentence.wanted))
            # The "cancel it" that takes all of it back does not ask to press "Cancel", but may mean that.
            wanted = sentence.wanted if text.taken_back is None else sentence.wanted & text.taken_back
            asked |= sends | wanted | {verb[1:] for verb in found if verb.startswith("?")}
        if text.taken_back is not None:
            asked |= text.taken_back
            refused |= asked
    return refused, asked


def still_refused(said: Iterable[Said], before: Iterable[str] = (), reader: Reader = FRESH) -> frozenset[str]:
    """What is refused after all of this. A later sentence can take back an earlier "no".

    These are verbs, with a "?" if they may as well be wanted, and with an "@" the names of controls and keys.
    """
    refused = _read_all(said, before, reader)[0]
    return frozenset(one for one in refused if one[:1] != "?" or one[1:] not in refused)


def asked_for(said: Iterable[Said], reader: Reader = FRESH) -> frozenset[str]:
    """The verbs that all of this asks for."""
    return frozenset(_read_all(said, (), reader)[1])


def for_later(refused: Iterable[str]) -> frozenset[str]:
    """What stays refused in later work. That may need Return or "OK" for something else."""
    return frozenset(r for r in refused if not (r.startswith("@") and set(r[1:].split()) & _EVERYDAY))


def is_refused(action: Action, refused: Iterable[str], *, surely: bool = False) -> bool:
    """Whether one of these refusals is about this step, by what it does or by its name."""
    refused = set(refused)
    if does(action, surely=surely) & refused:
        return True
    if action.draws or action.kind == "type":
        return False
    mine = _key_names(action) if action.keys is not None else set(plain(_label(action)).split()) - _KINDS
    named = [set(one[1:].split()) for one in refused if one.startswith("@")]
    return bool(mine) and any(one <= mine or (action.keys is None and mine <= one) for one in named)


def may_be_refused(action: Action, refused: Iterable[str], *, surely: bool = False) -> frozenset[str]:
    """What the person perhaps said not to do, and this step does."""
    return frozenset(does(action, surely=surely) & {one[1:] for one in refused if one.startswith("?")})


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
    return is_refused(action, still_refused([Said(request)]))


def is_yes(words: str, *, asked: bool = False) -> bool:
    """Whether some sentence is a yes and nothing else. "Okay" is one only if the person was ``asked``."""
    for sentence, question in _sentences(words):
        text = plain(sentence)
        agrees = _YES.search(text) or (asked and _AGREES.search(text))
        if agrees and not question and set(text.split()) <= _YES_WORDS:
            return True
    return False


def _label(action: Action) -> str:
    return action.target.label if action.target is not None else action.app or ""


def _key_names(action: Action) -> set[str]:
    keys = action.keys or ()
    return {*keys, *filter(None, (_KEY_NAMES.get(keys),))}


def _is_named(action: Action, text: str) -> bool:
    """Whether these words name the control, the app or the key, or the text to be typed."""
    words = set(text.split())
    if action.keys is not None:
        return bool(_key_names(action) & words)
    label = plain(_label(action))
    long = {word for word in label.split() if len(word) > 2} - {"the", "and", "for", "with", "your"}
    if long & words:
        return True
    if not long and label and re.search(rf"\b{_BEFORE_A_NAME} {re.escape(label)}\b", text):
        return True  # "To", "X", "Go"
    typed = plain(action.text or "")
    return (
        bool(typed)
        and re.search(rf"\b(?:type|write|enter|put|insert) {re.escape(typed)}\b", text) is not None
    )


def says_again(text: str) -> bool:
    """Whether this asks for something once more, or all the same."""
    return _AGAIN.search(plain(text)) is not None


def _only_says_again(text: str) -> bool:
    """The same, without saying what: "Should I try again?", not "Should I load the page again?"."""
    said = (plain(sentence) for sentence, _ in _sentences(text))
    return any(_AGAIN.search(one) and set(one.split()) <= _NOTHING_NAMED for one in said)


def _is_about(question: str, action: Action, *, latest: bool) -> bool:
    """Whether a yes to this question is a yes to this step."""
    named = _is_named(action, plain(question)) or does(action) & _taken_back(offered(question))
    return bool(named) or (latest and _only_says_again(question))


def allows(
    action: Action,
    words: str,
    *,
    question: str = "",
    old: bool = False,
    latest: bool = True,
    ran: bool = False,
) -> bool:
    """Whether new words of the person take back a "no" to this step.

    They name it, or say yes to a ``question`` about it. A yes to nothing in particular, or to trying again,
    is about the ``latest`` step that was turned down, and not if that is ``old``, from work before the last.
    For a step that may have ``ran`` already, a yes has to be to trying again.
    """
    if forbidden(action, words):
        return False
    doubt = any(_DOUBT.search(plain(sentence)) for sentence, _ in _sentences(words))
    latest = latest and not old
    if question:
        meant = _is_about(question, action, latest=latest)
    else:
        meant = latest and (not ran or _only_says_again(words))
    if meant and not doubt and (is_yes(words, asked=bool(question)) or _only_says_again(words)):
        return True
    for sentence, is_question in _sentences(words):
        text = plain(sentence)
        if is_question or _QUESTION.search(text) or _DOUBT.search(text):
            continue
        if does(action) & _taken_back(_wanted(text)) or _is_named(action, text):
            return True
        if "send" in does(action) and _ASKS_TO_SEND.search(text):
            return True
    return False
