"""For a request whose mode nobody has given: what its words settle, and which steps change little.

``guiding.py`` holds the steps of such a request until the mode is known. A plain English request must not pay
for that with a question, so its words are read here. The lists cover English alone. What is missing on them
costs one question to the model and never a step.
"""

from __future__ import annotations

import re

from .controls import Control
from .harmless import is_plain_and_undone, is_taken_back_at_once, only_moves_around
from .messages import Action
from .refusals import Said, asked_for
from .rules import plain

#: English verbs that ask for a step where a clause begins with them.
_VERBS = """
    activate add adjust align answer apply archive arrange attach book bookmark bring buy call cancel
    change check choose clean clear click close collapse compose connect continue convert copy create
    crop cut deactivate decrease delete deselect disable disconnect dismiss double download draft drag
    draw drop duplicate edit email empty enable enter erase exit expand export fill filter find fix flip
    format give go group hide highlight import increase insert install invite join jump keep launch log
    lower mail make mark maximise maximize merge message minimise minimize move mute name open order
    organise organize paste pause pay pick pin play post press print publish purchase put quit raise read
    record redo refresh reload remove rename replace reply reset resize restart restore resume return
    rotate run save scroll search select send set share show shrink shut sign skip sort split start
    submit subscribe summarise summarize swap switch take tap text tick tidy toggle translate turn type
    uncheck underline undo ungroup uninstall unmute unpin unselect unsubscribe untick update upload use
    write zoom
"""
#: Not "check where it is" or "find out why": those ask to be told something.
_NOT_THEN = r"(?! (?:out )?(?:where|how|whether|if|why|what|who|when|which)\b)"
_ASKS_FOR = (
    rf"(?:(?:{'|'.join(_VERBS.split())})\b(?!'){_NOT_THEN}|do (?!you\b|i\b|we\b|they\b)|carry on\b|"
    r"stop (?:the|my|this|that|\w+ing)\b|(?:tell|ask) (?!me\b|us\b|if\b))"
)
_LEADS = (
    r"(?:please|now|then|and|or|but|no|ok|okay|yes|so|well|just|also|next|first|finally|quickly|hey|hi|maximus|"
    r"um|uh|sorry|actually|instead|wait|(?:can|could|would|will) you|i (?:want|need|would like) you to|"
    r"i'd like you to|i said|i meant|i mean|let's|go ahead and|be so kind and)"
)
#: A clause that begins with a verb: "please open it", "can you add a row". One begins anew after "and".
_COMMAND = re.compile(rf"(?:^|\b(?:and|then|but|so|just) )(?:{_LEADS} )*{_ASKS_FOR}")
_CLAUSES = re.compile(r"\.(?!\w)|[,;:!?\n]+|\s[-–—]+\s")

#: Words that hardly any other language has. One of them says that a sentence is English.
_ENGLISH = frozenset(
    {"the", "this", "that", "these", "those", "it", "its", "my", "your", "you", "with", "not", "and", "sorry"}
    | {"mean", "one", "ones", "please", "instead", "rather", "actually", "of", "from", "have", "would"}
    | {"should", "they", "them", "then", "there", "first", "last", "both"}
)
_ASKS_TO_KNOW = re.compile(
    r"\b(?:what|which|where|who|whose|why|when|how|whether)\b|"
    r"^(?:is|are|was|were|does|do|did|has|have|can i|could i|should i|may i|tell|explain|describe)\b"
)
#: What begins an answer or a correction: "no, a bar chart", "now a pie chart", "yes, once more".
_OPENS = frozenset({"no", "now", "yes", "yeah", "ok", "okay", "again", "once", "also", "or", "a", "an"})
#: Words that no sentence ends on. What comes after a breath is its rest: "make this a", "bar chart".
_GOES_ON = frozenset(
    {"a", "an", "the", "my", "to", "and", "then", "or", "with", "of", "for", "from", "into", "as", "called"}
)
#: Many languages borrow "share" and "print": "share kahan hai" asks where it is. Without English homographs.
_ASKS_ELSEWHERE = frozenset(
    {"kahan", "kahaan", "kaha", "kidhar", "kaise", "kya", "kyon", "kyun", "kyu", "kab", "kaun", "kaunsa"}
    | {"wo", "wie", "warum", "wann", "welche", "welcher", "welches", "où", "quel", "quelle", "pourquoi"}
    | {"quand", "donde", "dónde", "como", "cómo", "cual", "cuál", "cuándo", "onde", "qual", "dove", "quale"}
    | {"waar", "hoe", "welke", "hvor", "hur", "gdzie", "jak", "nerede", "nasıl", "где", "как"}
)

#: Keys that move the focus or the caret, alone or with shift.
_MOVING = frozenset({"tab", "up", "down", "left", "right", "home", "end", "pageup", "pagedown"})


def commands(text: str) -> bool:
    """Whether these are English words that ask to do something: "please open it", and not "where is it"."""
    words = frozenset(plain(text).split())
    if words & _ASKS_ELSEWHERE or not (text.isascii() or words & _ENGLISH):
        return False
    if any(_COMMAND.search(plain(clause)) for clause in _CLAUSES.split(text)):
        return True
    # Speech has no commas: "I don't need the old draft delete it".
    return bool(words & _ENGLISH) and not asks_to_know(text) and bool(asked_for([Said(text)]))


def only_corrects(text: str) -> bool:
    """Whether a later sentence only says more about what was asked for: "sorry, I mean the documents"."""
    words = plain(text).split()
    return bool(words) and (words[0] in _OPENS or bool(_ENGLISH & set(words))) and not asks_to_know(text)


def goes_on(text: str, rest: str) -> bool:
    """Whether a sentence broke off, and ``rest`` can only be the end of it."""
    return bool(_GOES_ON & set(plain(text).split()[-1:])) and not asks_to_know(rest)


def asks_to_know(text: str) -> bool:
    """Whether these words ask to be told something."""
    words = plain(text)
    return _ASKS_TO_KNOW.search(words) is not None or bool(_ASKS_ELSEWHERE & set(words.split()))


def changes_little(action: Action, controls: tuple[Control, ...] | None) -> bool:
    """Whether a step may go although nobody has said that it is wanted done. In doubt, it does not.

    The name of a button in another language says nothing here, so only a few English ones count.
    ``controls`` are those of its picture, if they are known.
    """
    if action.keys is not None:
        *held, last = action.keys
        return last in _MOVING and set(held) <= {"shift"}
    if action.kind == "type":
        return re.search(r"[\r\n]", action.text or "") is None  # a new line may send it
    if action.kind == "right_click" or only_moves_around(action, controls):
        return True
    return is_taken_back_at_once(action, controls) or is_plain_and_undone(action, controls)
