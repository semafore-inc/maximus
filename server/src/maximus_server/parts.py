"""What the words alone tell about the parts of a sentence that goes on.

A model that is asked once more says which step still holds (``clear.py``), in every language, and that takes
as long as an answer. In plain English the words often say it at once: "turn on dark mode, then open ..." is
done with the switch at "then". That holds only if all that follows are plain orders of their own, such as
"open the notes". Nobody can list what else may follow and still belong to the part before: "and sounds for
Slack", "and white" of a folder's name, "and I said documents". So all of that waits as before, as does any
other language, a word that points back ("turn it off again"), and an "if" anywhere.

Which steps may start early at all is in ``harmless.py``. Nothing here lets another one go.
"""

from __future__ import annotations

import re
from itertools import dropwhile

from .hearing import must_finish
from .rules import may_limit, plain

#: A new part of a sentence begins with these. A "but" may take back what was before it.
NEXT = frozenset({"and", "then"})
#: A part with one of these leads somewhere or shows something, so its first step mostly changes nothing.
WAYS = frozenset({"open", "launch", "go", "show", "scroll", "find", "select"})
#: An order of its own begins with one of these. None is here that is mostly the second half of a name, as in
#: "find and replace", "save and close" or "cut and paste". All but "open" also need one of ``_LEADS`` after
#: them, for "the read and write access" and "the point and click settings".
_ORDERS = WAYS - {"find", "select"} | {"click", "press", "tap", "tick", "untick", "turn", "switch", "set"}
_ORDERS |= {"make", "type", "write", "add"}
#: May stand before an order, or after it, and change nothing.
_POLITE = frozenset({"please", "also", "thanks", "maximus"})
#: May follow the first word of an order: "go to the", "turn off my".
_LEADS = frozenset({"on", "off", "up", "down", "to", "the", "a", "an", "my", "our", "home"})
#: So many words may name a thing. With more, one of them may be about something else.
_NAME_WORDS = 2
#: No name has these. They say where, when or whether, and that may be meant for the part before.
_NO_NAME = frozenset(
    {"in", "on", "off", "to", "at", "for", "from", "of", "with", "without", "by", "during", "under", "over"}
    | {"the", "a", "an", "my", "our", "i", "me", "you", "we", "he", "she", "they", "so", "or", "but", "nor"}
    | {"is", "are", "was", "were", "be", "do", "does", "did", "not", "no", "said", "meant", "mean", "case"}
    | {"assuming", "supposing", "provided", "providing", "given", "correction", "disregard", "strike", "drop"}
    | {"today", "tonight", "tomorrow", "morning", "evening", "night", "day", "week", "weekend", "every"}
    | {"daily", "always", "never", "temporarily", "briefly", "beforehand"}
)
#: After the end of a part, these may still speak of it.
_POINTS_BACK = frozenset(
    {"it", "its", "that", "this", "them", "those", "these", "same", "again", "one", "both", "back"}
)
#: These say when to do something, or whether to.
_CONDITIONS = frozenset({"if", "when", "whenever", "once", "after", "while", "as", "unless", "until", "till"})
#: In the name of a control, these prove nothing. Neither does any word of one or two letters.
_COMMON = frozenset({"the", "and", "for", "with", "off", "out", "all", "new", "you", "your", "this", "that"})
#: Mostly followed by what they mean: "make this chart", "show me the".
_POINTS_AHEAD = frozenset({"this", "that", "these", "those", "me"})
_THANKS = re.compile(r"(?:(?:please|thanks|thank you|maximus)(?: |$))+")
#: These count as words that may limit the work, for "show me before you send it".
_SHOWS = re.compile(r"\b(?:show|tell) me\b")


def _words(text: str) -> list[str]:
    return plain(text).split()


def is_condition(text: str) -> bool:
    """Whether some word may say when to do something, or whether to."""
    return bool(_CONDITIONS & set(_words(text)))


def _is_order(words: list[str], over: bool) -> bool:
    """Whether these are one plain order, such as "open the notes". ``over``: no other word will follow."""
    rest = [word for word in words if word not in _POLITE]
    if not rest or rest[0] not in _ORDERS:
        return not rest and not over
    if rest[0] != "open" and not _LEADS & set(rest[1:2]):
        return False
    name = list(dropwhile(_LEADS.__contains__, rest[1:]))
    plain_name = not any(word in _NO_NAME or "'" in word for word in name)
    return plain_name and len(name) <= _NAME_WORDS and (bool(rest[1:]) or not over)


def _only_orders(words: list[str], over: bool, looks: bool = False) -> bool:
    """Whether all that follows a part are orders of their own. Unless ``over``, the last may go on.

    ``looks`` is whether that part changes nothing. If not, a "show me" may ask to see it first.
    """
    text = " ".join(words)
    if not looks and _SHOWS.search(text):
        return False
    if (_POINTS_BACK | _CONDITIONS) & set(words) or may_change_a_look(text):
        return False
    parts = re.split(r"\b(?:and|then)\b", text.replace("show me", "show"))
    orders = [part.split() for part in parts if part.strip()]
    if not orders:
        return not over
    return all(_is_order(one, over or one is not orders[-1]) for one in orders)


def _part_end(label: str, words: list[str]) -> int | None:
    """Where the part ends that names this control last: at the "and" or "then" after it."""
    names = {word for word in _words(label) if len(word) > 2} - _COMMON
    last = max((at for at, word in enumerate(words) if word in names), default=len(words))
    return next((at for at in range(last + 1, len(words)) if words[at] in NEXT), None)


def part_about(label: str, said: str, *, over: bool = False) -> str | None:
    """All words up to the end of the part that names this control last, if only other orders follow it.

    ``over`` is whether the person has finished the sentence. ``None`` if anything is not sure.
    """
    words = _words(said)
    end = _part_end(label, words)
    if end is None or is_condition(said) or not _only_orders(words[end:], over):
        return None
    return " ".join(words[:end])


def _added(known: str, now: str) -> list[str]:
    """The words that came after those that are ``known``. None if any of those is another one now."""
    was, words = _words(known), _words(now)
    return words[len(was) :] if was and words[: len(was)] == was else []


def only_grew(known: str, now: str) -> bool:
    """Whether a sentence got more words, and those that are ``known`` stayed as they were."""
    return bool(_added(known, now))


def only_thanks(known: str, now: str, kind: str) -> bool:
    """Whether a sentence only got a "please" or "thank you" more. ``kind`` is that of the step.

    In a text to type, those words may be a part of it.
    """
    added = " ".join(_added(known, now))
    return kind != "type" and _THANKS.fullmatch(added) is not None


def may_change_a_look(words: str) -> bool:
    """As ``may_limit``, for a step that changes nothing.

    "Show me" asks to see something. It holds up only what changes something.
    """
    return may_limit(_SHOWS.sub(" ", plain(words)))


def whole_way(known: str, now: str, label: str | None = None) -> bool:
    """Whether the model knew all of a part that leads somewhere, and only orders follow it.

    The sentence is finished. ``label`` is the control of a step, which that part has to name. ``None``: any
    part of it will do.
    """
    if not only_grew(known, now) or is_condition(now):
        return False
    words, count = _words(now), len(_words(known))
    if label is not None:
        ends = [_part_end(label, words)]
    else:
        ends = [at for at, word in enumerate(words) if word in NEXT]
    return any(end is not None and end <= count and _is_way(words, end) for end in ends)


def _is_way(words: list[str], end: int) -> bool:
    """Whether the part that ends here leads somewhere, and nothing but orders comes after it."""
    begin = max((at + 1 for at in range(end) if words[at] in NEXT), default=0)
    return bool(WAYS & set(words[begin:end])) and _only_orders(words[end:], over=True, looks=True)


def points_ahead(text: str) -> bool:
    """Whether the last word mostly needs the next one: "make this ..."."""
    return bool(_POINTS_AHEAD & set(_words(text)[-1:]))


def has_new_part(known: str, now: str) -> bool:
    """Whether a part is over that the model was not told of, so that it is worth asking about by now.

    One that leads somewhere is, at once. Another one is with one word more, because its step needs two words
    after it to start early (``clear.MORE_WORDS``).
    """
    words, was = _words(now), _words(known)
    ends = [at for at, word in enumerate(words) if word in NEXT]
    if not ends:
        return False
    whole = words[: ends[-1]]
    if len(whole) < 2 or must_finish(" ".join(whole)) or was[: len(whole)] == whole:
        return False
    begins = ends[-2] + 1 if len(ends) > 1 else 0
    return bool(WAYS & set(whole[begins:])) or len(words) > ends[-1] + 1
