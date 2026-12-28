"""How much to think about the next step: not at all where it is plain, and more where quick answers fail.

A quick answer takes about a second, one with thinking 3 to 7. Most steps are plain, such as a click on a
button that was just asked for, so thinking about all of them would only be slow. What asks for more is
known here without asking anybody: nothing has come of the last answers, the person says that it is wrong, a
finished request turned out not to be. And the quick model can say itself that it needs time.
"""

from __future__ import annotations

import re
from enum import IntEnum

from ..rules import has_negation, plain
from .question import repeats
from .request import Request

#: After so many answers in a row that brought nothing, the next one is thought about, and then thought about
#: more. The person is asked after six.
THINK_AT, HARD_AT = 2, 4
#: So often at most for one request. After that it goes on without, and the person is asked as before.
MOST_THOUGHTS = 12
#: A request is long enough for a plan with so many words, if it also has more than one part.
LONG = 12

_WRONG = re.compile(r"\b(?:wrong|instead|actually|other|another|meant|rather|different)\b")
_PARTS = re.compile(r"\b(?:and|then|after that|also)\b|[.;,](?=\s)")
#: Shorter ones, such as "no" and "stop", say all there is to know.
_FEW_WORDS = 3


class Effort(IntEnum):
    """How much the model thinks before it answers."""

    QUICK = 0
    THINK = 1
    HARD = 2


def corrects(text: str) -> bool:
    """Whether the person seems to say that something is not as they meant it."""
    words = plain(text)
    return len(words.split()) >= _FEW_WORDS and (has_negation(text) or _WRONG.search(words) is not None)


def why_think(request: Request) -> tuple[Effort, str]:
    """How much thought the next step is worth, and a word on the reason for the log."""
    if request.thoughts >= MOST_THOUGHTS:
        return Effort.QUICK, ""
    if request.stuck >= HARD_AT:
        return Effort.HARD, "still_stuck"
    if request.wants_time:
        return Effort.THINK, "asked_for_time"
    if request.stuck >= THINK_AT:
        return Effort.THINK, "stuck"
    if repeats(request.inputs) > 1:
        return Effort.THINK, "no_effect"
    # What the words mean was mostly judged already, and then it does not matter how they sound.
    news = request.unread and not request.understood and not request.speaking
    if news and request.inputs and corrects(request.sentences[-1].text):
        return Effort.THINK, "corrected"
    return Effort.QUICK, ""


def needs_plan(text: str) -> bool:
    """Whether a request has several parts, so that it is worth to think about their order first."""
    return len(plain(text).split()) >= LONG and _PARTS.search(text.strip().rstrip(".").lower()) is not None
