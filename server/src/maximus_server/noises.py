"""Speech that says nothing: "um", a cough, thanks, and what recognisers make up when nobody speaks.

This knows only what is listed. Whether words that nobody listed ask for something is for :mod:`.asking`.
"""

from __future__ import annotations

import re

from .hearing import with_digits
from .once import once
from .rules import plain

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
SAYS_NOTHING = _SOUNDS | _UNFINISHED | _EMPTY | _GREETS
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
MARKS = re.compile(r"<[^<>]*(?:>|$)|\{[^{}]*(?:\}|$)|\[[A-Za-z]+[ _]\d+\]|\b\w*[^\W_]_\w+\b")
MARK = re.compile(r"[\[(][^\[\]()\d]*(?:[\])]|$)|\*[^*\d]+\*|♪[^♪]*♪?")
_CREDITS = re.compile(
    r"(?:subtitles|captions|subtitled|captioned|transcribed|transcription|translated) by .*"
)
_LAST = re.compile(rf"(?:^| )(?:{'|'.join((*_MADE_UP, _HUMS, *sorted(_SOUNDS | _UNFINISHED)))})$")
_LONGEST = 80  # no phrase above has more letters


@once
def split_sounds(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The words without any "um", and the sounds that follow them."""
    words = plain(MARK.sub(" ", text))
    rest = words
    while found := _LAST.search(rest, max(0, len(rest) - _LONGEST)):
        rest = rest[: found.start()]
    said = tuple(word for word in rest.split() if not re.fullmatch(_HUMS, word))
    return with_digits(said), tuple(words[len(rest) :].split())


def meaning(text: str) -> str:
    """The words without punctuation, and without the sounds after them."""
    return " ".join(split_sounds(text)[0])


def says_nothing_yet(text: str, *, final: bool) -> bool:
    """Whether these are sounds, thanks or a greeting that may be for somebody else: "um", "hey Sam"."""
    words = plain(text).split()
    greets = bool(words) and words[0] in _GREETS and not final and len(words) <= 2
    nothing = _SOUNDS | _GREETS | (_EMPTY if final else frozenset())
    return greets or set(split_sounds(text)[0]) <= nothing or _CREDITS.fullmatch(plain(text)) is not None
