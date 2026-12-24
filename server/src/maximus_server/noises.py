"""Speech that says nothing: "um", a cough, thanks, and what recognisers make up when nobody speaks.

After words whose end is missing, only the person's next words let the work go on. This says what does not
count as such words. The lists may be too long, but not too short: all they do is make the work wait.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from .hearing import with_digits
from .rules import limits, plain

_SOUNDS = frozenset(
    {"huh", "well", "so", "like", "and", "thanks", "thank", "you", "please", "ok", "okay", "alright"}
    | {"bye", "goodbye", "yeah", "yep", "yup"}
)
#: No sentence ends with these.
_UNFINISHED = frozenset({"the", "an", "i", "to", "of"})
#: Nothing as a whole sentence, but they can be the end of one: "open it".
_EMPTY = frozenset({"a", "it", "is", "but", "then"})
#: "um", "uhh", "erm", "hmmm", "mhm", "ohh".
_HUMS = r"u+h*m*|e+r+m*|[aeo]+h+|h*m+|m+h+m+"
_GREETS = frozenset({"hey", "hi", "hello"})
#: Models that were trained on subtitles write these when it is quiet.
_MADE_UP = (
    r"(?:thanks|thank you)(?: (?:so|very) much)?"
    r"(?: for(?: (?:watching|listening|your time|your attention))?)?",
    r"please(?: like and)? subscribe(?: to (?:my|our|the) channel)?",
    r"(?:i'll |we'll )?see you(?: (?:later|soon|tomorrow|next(?: time)?|in the next(?: video| one)?))?",
    r"(?:i'm )?(?:so )?sorry",
    r"(?:\w+ )?by (?:the )?amara org(?: community)?",
    "ご視聴ありがとうございました",
)
#: "[Music]", "(keyboard clicking)": heard, not said. With a digit, it may be part of a phone number.
_MARK = re.compile(r"[\[(][^\[\]()\d]*(?:[\])]|$)|\*[^*\d]+\*|♪[^♪]*♪?")
_CREDITS = re.compile(
    r"(?:subtitles|captions|subtitled|captioned|transcribed|transcription|translated) by .*"
)
_LAST = re.compile(rf"(?:^| )(?:{'|'.join((*_MADE_UP, _HUMS, *sorted(_SOUNDS | _UNFINISHED)))})$")
_LONGEST = 80  # no phrase above has more letters


def _parts(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The words without any "um", and the sounds that follow them."""
    words = plain(_MARK.sub(" ", text))
    rest = words
    while found := _LAST.search(rest, max(0, len(rest) - _LONGEST)):
        rest = rest[: found.start()]
    said = tuple(word for word in rest.split() if not re.fullmatch(_HUMS, word))
    return with_digits(said), tuple(words[len(rest) :].split())


def meaning(text: str) -> str:
    """The words without punctuation, and without the sounds after them."""
    return " ".join(_parts(text)[0])


def says_nothing_yet(text: str, *, final: bool) -> bool:
    """Whether these are sounds, thanks or a greeting that may be for somebody else: "um", "hey Sam"."""
    words = plain(text).split()
    greets = bool(words) and words[0] in _GREETS and not final and len(words) <= 2
    nothing = _SOUNDS | _GREETS | (_EMPTY if final else frozenset())
    return greets or set(_parts(text)[0]) <= nothing or _CREDITS.fullmatch(plain(text)) is not None


def _same_word(known: str, word: str) -> bool:
    """Whether a word is one that we know, perhaps spelled differently, or not yet written to its end."""
    if word.startswith(known):
        return True
    return not (known + word).isdigit() and SequenceMatcher(None, known, word).ratio() >= 0.7


def says_the_same(known: str, text: str) -> bool:
    """Whether these are the words that are ``known``, or fewer. Some may be spelled differently now."""
    (was, _), (words, _) = _parts(known), _parts(text)
    warns = bool(set(limits(" ".join(words))) - set(limits(known)))
    return not warns and len(words) <= len(was) and all(map(_same_word, was, words))


def adds_nothing(known: str, text: str, *, final: bool) -> bool:
    """Whether speech whose end is missing says no more now than the words that are ``known`` of it.

    The real end of the same sentence is no such thing: that repeats all of its words, and adds no sound.
    """
    (was, sounds), (words, after) = _parts(known), _parts(text)
    nothing = says_the_same(known, text) if known or not final else says_nothing_yet(text, final=True)
    heard_all = len(words) == len(was) and sounds[: len(after)] == after
    whole = bool(known) and heard_all and not _MARK.search(text)
    return nothing and not (final and whole)
