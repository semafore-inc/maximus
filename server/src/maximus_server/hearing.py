"""What growing speech means for the request: more detail, a correction, or not for us.

These are fast rules that run on every partial result, so that a correction stops old work at once.
The model has the last word on meaning: it can still answer ``ignore`` or ``change``.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import Enum

from .messages import Word, WordUpdate
from .rules import RISKY_VERBS, has_negation, may_limit, open_negation, plain
from .spelling import missing

#: How many utterances one request can have. A "don't" must not be forgotten while the work goes on.
KEEP = 200


class Relation(Enum):
    """How new words relate to the request so far."""

    NEW = "new"
    SAME = "same"
    MORE = "more"
    HOLD = "hold"
    CHANGED = "changed"
    ABANDONED = "abandoned"
    ASIDE = "aside"


@dataclass(frozen=True)
class Judgement:
    """What to do about an update. ``ready`` means it is worth asking the model now."""

    relation: Relation
    ready: bool


@dataclass(frozen=True)
class Utterance:
    """One utterance as heard so far."""

    id: str
    text: str
    tokens: tuple[str, ...]
    final: bool
    handled: int  # correction words before this position have been dealt with
    aside: bool = False
    typed: bool = False
    words: tuple[Word, ...] = ()
    corrected: bool = False
    stopped_at: int | None = None  # this many of its words belong to a request that is over
    grown: int = 0  # rises with every change of any utterance, to tell which words are the newest
    began: int = 0  # the same when it was first heard


_CUES: tuple[tuple[str, ...], ...] = (
    ("no", "wait"), ("wait", "no"), ("scratch", "that"), ("i", "mean"), ("i", "meant"),
    ("not", "that"), ("no",), ("nope",), ("wait",), ("actually",), ("sorry",), ("oops",),
)  # fmt: skip
_CUES_FROM = {word: tuple(cue for cue in _CUES if cue[0] == word) for word in {cue[0] for cue in _CUES}}
_GIVE_UP: frozenset[tuple[str, ...]] = frozenset(
    {("never", "mind"), ("nevermind",), ("forget", "it"), ("forget", "that"), ("cancel", "that")}
    | {("cancel", "it"), ("stop",), ("stop", "it"), ("stop", "that"), ("cancel",)}
)
#: Around the words above, these change nothing: "please stop", "okay, cancel that now".
_POLITE = frozenset({"please", "ok", "okay", "now", "maximus", "hey", "just", "thanks", "um", "uh", "oh"})
_HESITATES = frozenset({"no", "nope", "wait", "actually", "sorry", "oops", "hold", "on", "and", "um", "uh"})
#: "with no border" and "there is no rush" are not corrections.
_NO_BEFORE = frozenset(
    {"with", "has", "have", "is", "are", "there's", "there", "or", "means", "say", "says", "yes"}
)
_NOT_A_CUE_BEFORE: dict[str, frozenset[str]] = {
    "no": frozenset({"problem", "worries", "thanks", "need", "rush", "hurry", "longer", "matter", "more"}),
    "wait": frozenset({"for", "until", "till"}),
    "actually": frozenset({"also", "that's", "yes", "yeah", "thanks", "good", "great"}),
    "sorry": frozenset({"about", "for"}),
}

_DANGLING = frozenset(
    [
        "a",
        "an",
        "the",
        "this's",
        "to",
        "into",
        "onto",
        "in",
        "on",
        "at",
        "of",
        "for",
        "from",
        "with",
        "without",
        "by",
        "as",
        "and",
        "or",
        "but",
        "then",
        "so",
        "if",
        "when",
        "that's",
        "is",
        "are",
        "was",
        "be",
        "been",
        "it's",
        "i'm",
        "i'd",
        "i'll",
        "you",
        "can",
        "could",
        "would",
        "should",
        "will",
        "please",
        "my",
        "your",
        "our",
        "their",
        "his",
        "her",
        "its",
        "more",
        "very",
        "not",
        "don't",
        "dont",
        "do",
        "never",
        "um",
        "uh",
        "er",
        "hmm",
        "like",
        "just",
        "also",
        "which",
        "what",
        "where",
        "between",
        "than",
        "next",
        "until",
    ]
)
_BREAKS = frozenset({"and", "then", "but"})
_SMALL = _DANGLING | _BREAKS | frozenset({"this", "that", "these", "those", "it", "here", "there", "me"})

_GREETING = re.compile(
    r"^(?i:hey|hi|hello|thanks|thank you|okay|ok|sorry),? +([A-Z][a-z]+)\b"
    r"(?:,| can | could | are | do | did | is |$)"
)
_ASIDE = re.compile(
    r"\b(?:(?:i'm|i am|we're|we are) (?:still )?on (?:a call|the phone)|"
    r"(?:i'll )?call you(?: back)?|talk to you later|be right there|"
    r"i'll be there)\b"
)
_NOT_NAMES = frozenset({"Maximus", "There", "Please", "Can", "Could", "Open", "Now", "So", "Let", "The"})


def _is_aside(text: str) -> bool:
    if "maximus" in text.lower() or may_limit(text):
        return False  # "Sam, wait": only the model can tell who was meant
    greeting = _GREETING.match(text.strip())
    if greeting and greeting.group(1) not in _NOT_NAMES:
        return True
    return _ASIDE.search(plain(text)) is not None


def _gives_up(tokens: tuple[str, ...]) -> bool:
    """Whether this says nothing but "stop" or the like, also as "no wait, stop, stop"."""
    words = tuple(word for word in tokens if word not in _POLITE)
    at, gave_up = 0, False
    while at < len(words):
        size = next((n for n in (2, 1) if words[at : at + n] in _GIVE_UP), 0)
        if not size and words[at] not in _HESITATES:
            return False
        gave_up = size > 0
        at += size or 1
    return gave_up


def gives_up(text: str) -> bool:
    """Whether these words are only a "stop", a "never mind" or the like."""
    return _gives_up(tuple(plain(text).split()))


def is_side_talk(text: str) -> bool:
    """Whether these words are plainly for somebody else."""
    return _is_aside(text)


def wants_nothing(text: str) -> bool:
    """Whether these words are only a "stop" or the like, said while there is no work."""
    return _wants_nothing(tuple(plain(text).split()))


def _wants_nothing(tokens: tuple[str, ...]) -> bool:
    """The same without work that it could end. "Cancel" may then be about something on the screen."""
    return _gives_up(tokens) and "cancel" not in tokens


def _cue_at(tokens: tuple[str, ...], start: int) -> tuple[int, int] | None:
    """The first correction phrase from ``start``: its position and the position after it."""
    for i in range(start, len(tokens)):
        for cue in _CUES_FROM.get(tokens[i], ()):
            end = i + len(cue)
            if tokens[i:end] != cue:
                continue
            following = tokens[end] if end < len(tokens) else ""
            if following in _NOT_A_CUE_BEFORE.get(cue[-1], frozenset()):
                continue
            if cue == ("no",) and i > 0 and tokens[i - 1] in _NO_BEFORE:
                continue
            return i, _after_cues(tokens, end)
    return None


def _after_cues(tokens: tuple[str, ...], at: int) -> int:
    """Skips further correction words, as in "no wait sorry"."""
    single = {c[0] for c in _CUES if len(c) == 1}
    while at < len(tokens) and tokens[at] in single:
        at += 1
    return at


def _grew(old: tuple[str, ...], new: tuple[str, ...]) -> bool:
    """Whether ``new`` only adds to ``old``, allowing its last word to have been unfinished."""
    if not old:
        return True
    head = len(old) - 1
    return len(new) >= len(old) and new[:head] == old[:head] and new[head].startswith(old[head])


_ONES = """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen
    sixteen seventeen eighteen nineteen"""
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety"
_VALUES = {w: n for n, w in enumerate(_ONES.split())} | {
    w: 10 * n for n, w in enumerate(_TENS.split(), start=2)
}


def _joins(value: int, group: int) -> bool:
    """Whether a number word goes on with the number so far: "twenty" "five", but not "two" "three"."""
    if value >= 10:
        return group % 100 == 0
    return value > 0 and group % 10 == 0 and group % 100 != 10


def with_digits(tokens: tuple[str, ...]) -> tuple[str, ...]:
    """Writes "twenty five" as "25", because recognisers change between the two while they listen."""
    out: list[str] = []
    thousands, group = 0, 0
    open_number = False
    for word in (*tokens, ""):
        value = _VALUES.get(word)
        if open_number and value is not None and (thousands or group) and _joins(value, group):
            group += value
        elif open_number and word == "hundred" and 0 < group < 10:
            group *= 100
        elif open_number and word == "thousand" and group and not thousands:
            thousands, group = group * 1000, 0
        else:
            out += [str(thousands + group)] if open_number else []
            thousands, group, open_number = 0, value or 0, value is not None
            out += [word] if value is None and word else []
    return tuple(out)


def _lost_meaning(old: tuple[str, ...], new: tuple[str, ...]) -> bool:
    """Whether a word that matters in ``old`` is gone from ``new``, not merely spelled differently.

    So many new words that they cannot all be compared are another sentence.
    """
    gone, too_many = missing(tuple("" if word in _SMALL else word for word in old[:-1]), (*new, ""))
    return bool(gone) or too_many


def _last_clause(tokens: tuple[str, ...]) -> tuple[str, ...]:
    for i in range(len(tokens) - 1, -1, -1):
        if tokens[i] in _BREAKS:
            return tokens[i + 1 :]
    return tokens


def must_finish(text: str) -> bool:
    """Whether the last part of unfinished speech is too risky to act on, even after a pause."""
    clause = _last_clause(tuple(plain(text).split()))
    return bool(set(clause) & RISKY_VERBS) or has_negation(" ".join(clause))


def _ready(tokens: tuple[str, ...], text: str) -> bool:
    return len(tokens) >= 2 and tokens[-1] not in _DANGLING and not must_finish(text)


def count_words(words: Iterable[str]) -> int:
    """How many words these are, however the recogniser writes numbers."""
    return len(with_digits(tuple(plain(" ".join(words)).split())))


def what_follows(words: list[str], count: int) -> str:
    """What follows the first ``count`` words. A "don't" just before that goes on in what follows."""
    at = bisect_right(range(len(words) + 1), count, key=lambda end: count_words(words[:end])) - 1
    if not words[at:]:
        return ""
    return " ".join(filter(None, (open_negation(" ".join(words[:at])), *words[at:])))


class Transcript:
    """Everything heard, by utterance, and how each update relates to what came before."""

    def __init__(self) -> None:
        self._utterances: dict[str, Utterance] = {}
        self._lengths: dict[str, int] = {}  # all words of an utterance, also those from before a stop
        self._changes = 0

    def _stopped(self, said: Utterance) -> Utterance:
        """An utterance that belongs to work that ends now. An unfinished one may go on after that."""
        length = self._lengths.get(said.id, count_words(said.text.split()))
        so_far = said.stopped_at if said.final else length
        return Utterance(said.id, "", (), True, 0, aside=True, stopped_at=so_far)

    def text(self, utterance: str) -> str:
        """The latest text of one utterance."""
        found = self._utterances.get(utterance)
        return found.text if found else ""

    def get(self, utterance: str) -> Utterance | None:
        """One utterance."""
        return self._utterances.get(utterance)

    def texts(self, names: Iterable[str]) -> list[tuple[str, str]]:
        """Name and text of these utterances, in the order in which they began."""
        wanted = set(names)
        return [(name, said.text) for name, said in self._utterances.items() if name in wanted]

    def newest_last(self, names: Iterable[str]) -> list[str]:
        """Those of these utterances that are known, in the order in which they got their last words."""
        known = [self._utterances[name] for name in names if name in self._utterances]
        return [said.id for said in sorted(known, key=lambda said: said.grown)]

    def after_others(self, names: Iterable[str]) -> tuple[Utterance, ...]:
        """Those of these utterances that began after all words that are not among them, oldest first.

        Words that were left out may have been a correction. What was said since does not need them.
        """
        ours = set(names)
        others = max(
            (said.grown for said in self._utterances.values() if said.id not in ours and said.text), default=0
        )
        known = map(self.get, self.newest_last(ours))
        return tuple(said for said in known if said is not None and said.began > others)

    def newest(self) -> int:
        """Rises with every change of the words of anybody."""
        return self._changes

    def mark_aside(self, utterance: str) -> None:
        """Notes that an utterance was not meant for us."""
        if found := self._utterances.get(utterance):
            self._utterances = {**self._utterances, utterance: replace(found, aside=True)}

    def close(self) -> None:
        """Ends every utterance. What is still being said belongs to what was just stopped.

        Only the number of its words is kept, so that newer ones can be told from them.
        """
        self._utterances = {name: self._stopped(said) for name, said in self._utterances.items()}

    def stop(self, utterance: str) -> None:
        """The same for one utterance."""
        if found := self._utterances.get(utterance):
            self._utterances = {**self._utterances, utterance: self._stopped(found)}

    def after_stop(self, update: WordUpdate, *, active: bool) -> WordUpdate | None:
        """What was said since the request ended, in speech that had begun before it did.

        ``None`` if that is nothing, or cannot stop or limit newer work. It is not a request of its own.
        """
        old = self._utterances.get(update.utterance)
        words = update.text.split()
        if words:
            lengths = {**self._lengths, update.utterance: count_words(words)}
            self._lengths = dict(list(lengths.items())[-KEEP:])
        if old is None or old.stopped_at is None:
            return update
        rest = replace(update, text=what_follows(words, old.stopped_at), words=())
        if old.final and not (active and may_limit(rest.text)):
            return None
        if old.final:
            fresh = Utterance(old.id, "", (), False, 0, stopped_at=old.stopped_at)
            self._utterances = {**self._utterances, old.id: fresh}
        return rest

    def update(self, update: WordUpdate, *, active: bool, typed: bool = False) -> Judgement:
        """Takes in an update. ``active`` says whether there is a request that it may change."""
        tokens = tuple(plain(update.text).split())
        old = self._utterances.get(update.utterance)
        if not tokens or (old and old.final):
            return Judgement(Relation.SAME, False)
        relation, handled = self._relate(old, tokens, update, active, typed)
        self._changes += 1
        self._utterances = {
            **dict(list(self._utterances.items())[-KEEP:]),
            update.utterance: Utterance(
                update.utterance,
                update.text,
                tokens,
                update.final,
                handled,
                relation is Relation.ASIDE,
                typed,
                update.words,
                relation is Relation.CHANGED or (old is not None and old.corrected),
                old.stopped_at if old is not None else None,
                old.grown if old is not None and old.tokens == tokens else self._changes,
                old.began if old is not None else self._changes,
            ),
        }
        quiet = relation in (Relation.HOLD, Relation.ASIDE, Relation.ABANDONED)
        ready = not quiet and (update.final or _ready(tokens, update.text))
        return Judgement(relation, ready)

    def _relate(
        self,
        old: Utterance | None,
        tokens: tuple[str, ...],
        update: WordUpdate,
        active: bool,
        typed: bool,
    ) -> tuple[Relation, int]:
        handled = old.handled if old else 0
        was_aside = old is not None and old.aside and (old.tokens == tokens or not may_limit(update.text))
        nothing = update.final and not tokens and (old is None or not old.tokens)  # a noise
        if not typed and (was_aside or nothing or _is_aside(update.text)):
            return Relation.ASIDE, handled
        if not active and _wants_nothing(tokens):
            return (Relation.ABANDONED if update.final else Relation.HOLD), 0
        if old is None and not active:
            return Relation.NEW, len(tokens)
        if old and old.tokens == tokens and not update.final:
            return Relation.SAME, handled
        tail = tokens[handled:]
        if _gives_up(tail) or _gives_up(tokens):
            return (Relation.ABANDONED if update.final else Relation.HOLD), handled
        was, now = with_digits(old.tokens if old else ()), with_digits(tokens)
        if old and not _grew(was, now):
            negation = has_negation(old.text) != has_negation(update.text)
            if negation or _lost_meaning(was, now):
                return Relation.CHANGED, len(tokens)
        cue = _cue_at(tokens, handled)
        if cue is not None:
            if cue[1] < len(tokens) or update.final:
                return Relation.CHANGED, len(tokens)
            return Relation.HOLD, cue[0]
        if self._instead(old, tokens, handled, update.final):
            return Relation.CHANGED, len(tokens)
        return (Relation.SAME if old and old.tokens == tokens else Relation.MORE), handled

    @staticmethod
    def _instead(old: Utterance | None, tokens: tuple[str, ...], start: int, final: bool) -> bool:
        """Whether "use bars instead" corrects an earlier request. "Bars instead of lines" does not."""
        if (old is not None and old.corrected) or "instead" not in tokens[start:]:
            return False
        following = tokens[tokens.index("instead", start) + 1 :]
        return following[0] != "of" if following else final  # "of" may still come
