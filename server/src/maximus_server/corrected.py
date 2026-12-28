"""What the person took back: "not Bob, Anna", "April rather than March", "sorry, I mean the documents".

English only, like ``intent.py``, which asks here whether a step uses such a thing all the same.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from .rules import plain
from .verbs import BASE

_UNTIL = r"(?=[,;:!?]|\.(?:\s|$)|\s+(?:but|instead|and|i meant|i said|use|take|please)\b|$)"
_REJECTS = re.compile(
    rf"(?:\b([\w']+)\s+)?\b(not|instead of|rather than|rather \w+ than)\s+([^,;:!?]*?){_UNTIL}"
)
_NO = r"(?:don't|dont|do not|never)"
#: Ways to say it about one thing: "don't call it Draft", "anything but red".
_REFUSES = re.compile(
    rf"\b(?:{_NO} (?:call|name|use|pick|choose|take|write|type|select)(?: (?:it|them|that|this))?"
    rf"|(?:anything|everything|anyone|everyone|any \w+|all) (?:but|except)(?: for)?)\s+([^,;:!?]*?){_UNTIL}"
)
#: The same, if nothing is to be done with it: "I don't need the old draft, delete it" is no such thing.
_UNWANTED = re.compile(rf"\bi {_NO} (?:want|like|need)\s+([^,;:!?]*?){_UNTIL}")
#: "No, leave the second row, delete the third."
_LEFT_ALONE = re.compile(rf"^(?:no,? )?(?:leave|skip)\s+([^,;:!?]*?){_UNTIL}")
_GETS_RID = re.compile(
    r"\b(?:delete|remove|close|trash|cancel|hide|uninstall|archive|erase|discard|drop|clear|unsubscribe|rid)\b"
)
#: After one of these, "not" says how things are or what not to do. ``refusals.py`` reads the commands.
_BEFORE_NOT = frozenset(
    {"do", "did", "does", "is", "was", "are", "am", "were", "be", "been", "should", "would", "could", "can"}
    | {"will", "must", "may", "might", "shall", "have", "has", "had", "if", "or", "why", "whether", "i'm"}
    | {"it's", "that's", "he's", "she's", "we're", "you're", "they're", "maybe", "perhaps", "probably"}
    | {"course", "certainly", "but", "as", "to"}
)
_NO_THING = frozenset(
    {"yet", "now", "sure", "really", "quite", "only", "just", "so", "too", "very", "it", "right", "correct"}
    | {"true", "necessary", "needed", "bad", "good", "working", "here", "there", "anymore", "again", "to"}
    | {"exactly", "always", "much", "many", "all", "enough", "like", "what", "how", "even", "at", "yes", "no"}
)
SMALL = frozenset(
    {"the", "a", "an", "to", "in", "on", "at", "for", "with", "my", "that", "this", "from", "one", "ones"}
    | {"of"}
)
MAX_CORRECTED = 4  #: A longer phrase after "not" is a sentence, not a name.

#: What follows takes the place of something in the sentences before, without saying of what.
_MEANS = re.compile(
    r"^(?:(?:no|nope|sorry|oops|whoops|actually|wait|um|uh|oh|ah) )*"
    r"(?:i (?:mean|meant)|(?:it|that|this) should (?:be|say|read)|make (?:that|it)|i said)\b"
    r"|^(?:no|sorry|oops|whoops) (?!thanks?\b|problem\b|worries\b)(?:\w+ ?){1,3}$"
)
#: "A pie chart, no, a bar". Not "no rush".
_NO_WAIT = re.compile(
    r"\bno (?!(?:rush|hurry|problem|worries|matter|need|longer|more|one|idea|doubt|other|thanks)\b)(?:wait )?"
)


@dataclass(frozen=True)
class Rejected:
    """What one sentence says "not" to."""

    at: int  #: Which sentence.
    phrase: frozenset[str]
    bare: bool  #: Whether it followed a bare "not", which needs no earlier sentence to make sense.
    said: str  #: The words in their order.


def rejected(said: tuple[str, ...]) -> Iterator[Rejected]:
    """What each sentence says "not" to, the newest sentence first."""
    for at in range(len(said) - 1, -1, -1):
        for phrase, bare in _named(said[at]):
            subject = " ".join(sorted(phrase, key=plain(said[at]).split().index))
            yield Rejected(at, phrase, bare, subject)


def is_wanted_again(one: Rejected, said: tuple[str, ...]) -> bool:
    """Whether a later sentence names it without a "not": "sorry, Bob is right"."""
    later = said[one.at + 1 :]
    return any(one.phrase <= _words(text) and one.phrase not in _phrases(text) for text in later)


def was_asked_for(one: Rejected, said: tuple[str, ...]) -> bool:
    """Whether an earlier sentence named it."""
    return any(one.phrase <= _words(text) for text in said[: one.at])


def replaced(said: tuple[str, ...]) -> Iterator[tuple[frozenset[str], frozenset[str]]]:
    """Words before and after each correction that does not say what it corrects: "no, I meant Chrome"."""
    texts = [plain(text) for text in said]
    for at, text in enumerate(texts):
        if at and _MEANS.match(text):
            yield _set(" ".join(texts[:at])), _set(" ".join(texts[at:]))
        turn = _NO_WAIT.search(text)
        if turn is not None and turn.start():
            yield _set(text[: turn.start()]), _set(" ".join([text[turn.end() :], *texts[at + 1 :]]))


def _set(text: str) -> frozenset[str]:
    return frozenset(text.split()) - SMALL


def _words(text: str) -> frozenset[str]:
    return frozenset(plain(text).split())


def _phrases(sentence: str) -> tuple[frozenset[str], ...]:
    """The names that one sentence says "not" to, as sets of words."""
    return tuple(phrase for phrase, _ in _named(sentence))


def _named(sentence: str) -> tuple[tuple[frozenset[str], bool], ...]:
    """The same, each with whether it needs no earlier sentence."""
    text, found = sentence.lower().replace("’", "'"), []
    for one in _REJECTS.finditer(text):
        before, word, listed = one[1], one[2], plain(one[3]).split()
        if word == "not":
            listed = _without_to(listed, text[: one.start(2)])
            if before in _BEFORE_NOT:
                continue
        found.append((listed, word == "not", text[one.end() :]))
    found += [(plain(one[1]).split(), True, text[one.end() :]) for one in _REFUSES.finditer(text)]
    found += [
        (plain(one[1]).split(), False, text[one.end() :])
        for one in _UNWANTED.finditer(text)
        if not _GETS_RID.search(text[one.start() :])
    ]
    found += [(plain(one[1]).split(), False, text[one.end() :]) for one in _LEFT_ALONE.finditer(text)]
    names = []
    for listed, bare, rest in found:
        phrase = frozenset(listed) - SMALL
        no_name = not listed or (bare and _is_no_name(listed[0]))
        # "Tell Anna, not Bob, that Bob is late": the words come again, so they are no name to keep away from.
        if not no_name and 0 < len(phrase) <= MAX_CORRECTED and not phrase <= _words(rest):
            names.append((phrase, bare))
    return tuple(names)


def _without_to(listed: list[str], before: str) -> list[str]:
    """ "To Berlin, not to Bern" names a place, and "not at the top" does. "Not to worry" names nothing."""
    if listed[:1] == ["to"] and re.search(r"\bto\s+\w", before):
        return listed[1:]
    return listed[2:] if listed[:1] in (["at"], ["in"], ["on"]) and listed[1:2] == ["the"] else listed


def _is_no_name(word: str) -> bool:
    """Whether the word after "not" begins something else than a name: "not yet", "not sending"."""
    return word in _NO_THING or word in BASE
