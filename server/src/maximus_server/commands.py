"""The commands in an English sentence: "make it bold and send it to Ana" holds "make" and "send".

A word such as "send" is said for many reasons: "find the send button", "should I send it?", "he told me to
send it". It is a command only where one begins. Whatever does not clearly look like a command is left out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .rules import plain
from .verbs import PLAIN

#: What may come before a command.
_LEADS_IN = re.compile(
    r"^(?:(?:and|then|now|please|also|so|but|ok|okay|yes|yeah|yep|sure|great|good|perfect|cool|fine|alright|"
    r"right|well|um|uh|hey|hi|oh|maximus|just|finally|next|lastly|first|second|third|afterwards|quickly|"
    r"thanks|thank you|after that|go ahead|go and|go|kindly|actually|"
    r"(?:can|could|would|will) (?:you|we)|you (?:can|may|should|could)|"
    r"(?:i|we) (?:want|need|would like|want you|need you|would like you) to|"
    r"(?:i'd|we'd) (?:like|love|want) (?:you )?to|let's|let us|make sure (?:to|you)|try to|time to|"
    r"i (?:want|need) it to)(?: |$))+"
)
#: "I also want the weekly summary" asks for it as well.
_WANTS = re.compile(r"^(?:i|we|i'd|we'd)(?: also| really| just| would)* (?=(?:want|need|like)\b)")
_PARTS = re.compile(r"[,;:.!?\n–—]+|\band\b|\bthen\b|\bbut\b")
_NO = re.compile(
    r"\b(?:\w+n't|dont|do not(?! disturb)|(?<!\bdo )not|never|without|no|"
    r"(?<!press )(?<!click )(?<!hit )(?<!the )stop|nobody|nothing|avoid|instead of|rather than)\b"
)
#: What follows these may be words to write down, and no command at all: "write call mum and buy milk".
_DICTATES = re.compile(
    r"\b(?:write|type|say|says|enter|note|reminder|remind|called|named|titled|saying|reading|add|insert|put|replace|"
    r"rename|reply|answer|tell|text|message|mail|email|search|find|look|list|draft|dictate|translate|"
    r"with the (?:text|words))\b"
)
#: Not for now: "send it when I tell you". But "press Stop when it shows 7" is for the model to see,
#: and "the plan for tomorrow" is a thing.
_NOT_YET = re.compile(
    r"\b(?:(?:if|when|whenever|once|after|as soon as) (?:i|i'm|i've|we|we're|we've|he|she|they|my|"
    r"somebody|someone)|"
    r"until|till|unless|before|later|myself|yourself|someday|eventually|"
    r"(?<!for )(?<!of )(?<!from )(?<!about )(?:tomorrow|tonight|next \w+|monday|tuesday|"
    r"wednesday|thursday|friday|saturday|sunday)|"
    r"(?:in|within) (?:a|an|\w+) (?:minutes?|hours?|days?|weeks?|while|bit|moment|seconds?)|at \d+)\b"
)
#: Where the text of a message begins: "tell Ana that I am late".
_CONTENT = re.compile(r"\b(?:that|i|i'm|i'll|i've|we|we're|we'll|saying|he|she|it's|the|to say|about)\b")
PRESSES = frozenset(
    {"press", "click", "hit", "tap", "push", "choose", "select", "pick", "use", "tick", "check"}
)
_POINTS = frozenset({"it", "this", "that", "them", "these", "those", "one", "him", "her", "me"})
_AFTER = _POINTS | {
    "now",
    "please",
    "off",
    "away",
    "right",
    "too",
    "all",
    "straight",
    "immediately",
    "thanks",
    "thank",
}
_AFTER |= {"you", "then", "for", "both", "again", "maximus", "out", "over", "up", "in"}
_WRITTEN = frozenset({"mail", "email", "message", "reply", "note", "draft", "answer", "text", "form"})
#: Nobody paused, but a command begins here: "make it blue send it". Not after these words.
_NOT_AFTER = frozenset(
    """
to not never write type i we you they he she who it's or should will would can could might may must says
say said tell translate spell pronounce told me us him her if when that which the a an your my before
after until don't didn't won't can't cannot without about how why where what whether button word words
text called named
""".split()  # noqa: SIM905
)
#: "Submit is misspelled", "send means that it goes out".
_IS_NAMED = frozenset({"is", "was", "are", "means", "isn't", "looks", "has", "should", "button", "key"})
_WRITES_TO = re.compile(r"^(?:tell|mail|email|e-mail|text|message|reply|respond|answer|notify|ping|let)\b")


@dataclass(frozen=True)
class Command:
    """One command: its verb, and the words after it."""

    verb: str
    rest: tuple[str, ...]

    @property
    def text(self) -> str:
        """All of its words."""
        return " ".join((self.verb, *self.rest))

    @property
    def points(self) -> bool:
        """Whether it names nothing, as in "send it"."""
        return set(self.rest) <= _AFTER

    @property
    def is_about_it(self) -> bool:
        """Whether it is about what was just written, and no part of the text: "send it to Bob"."""
        named = bool(set(self.rest[:1]) & _POINTS) or bool(set(self.rest[1:2]) & _WRITTEN)
        return self.points or named or self.verb in PRESSES

    @property
    def points_nowhere(self) -> bool:
        """Whether nothing follows but "now" and the like."""
        return set(self.rest) <= _AFTER - _POINTS


def _split(sentence: str) -> list[tuple[str, bool]]:
    """The parts of a sentence, and whether "and" ties each to the one before."""
    text = sentence.lower().replace("’", "'")
    found: list[tuple[str, bool]] = []
    at, tied = 0, False
    for mark in [*_PARTS.finditer(text), None]:
        words = plain(text[at : mark.start() if mark else len(text)]).split()
        begin = 0
        for i in range(1, len(words) - 1):  # "make it blue send it"
            if words[i] in PLAIN and words[i + 1] in _POINTS and words[i - 1] not in _NOT_AFTER:
                found.append((" ".join(words[begin:i]), tied))
                begin, tied = i, False
        if words[begin:]:
            found.append((" ".join(words[begin:]), tied))
        if mark is None:
            break
        at, tied = mark.end(), mark.group(0) == "and" or (tied and not words)
    return found


def commands(sentence: str) -> list[Command]:
    """Every command of a sentence, in order."""
    found: list[Command] = []
    refused = dictated = False
    for part, tied in _split(sentence):
        refused = tied and refused  # "don't save and close it"
        text = _begin(part)
        verb, *rest = text.split() or [""]
        if _NO.search(part) or not verb:
            no = _NO.search(part)
            text = part[: no.start()].strip() if no is not None else ""
            refused = refused or (no is not None and _DICTATES.search(text) is None)  # not in "type stop"
            text = _begin(text)
            verb, *rest = text.split() or [""]
        if not verb and part.startswith("stop "):  # "stop the recording". It asks for nothing else
            verb, *rest = part.split()
        command = Command(verb, tuple(rest))
        begins = (
            bool(verb) and not _IS_NAMED & set(rest[:1]) and not (tied and refused and not _NO.search(part))
        )
        if begins and _is_for_now(command) and (not dictated or command.is_about_it):
            found.append(command)
        dictated = dictated or _DICTATES.search(part) is not None
    return found


def _begin(part: str) -> str:
    """The words from the first verb on."""
    return _WANTS.sub("", _LEADS_IN.sub("", part))


def _is_for_now(command: Command) -> bool:
    text = command.text
    if _WRITES_TO.match(text) and (content := _CONTENT.search(text, len(command.verb))):
        text = text[: content.start()]
    return _NOT_YET.search(text) is None
