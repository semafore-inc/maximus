"""Whether the person only asks to be shown something, so that nothing may be changed for them.

The model is told the same in rule 10 of ``prompt.py``, and may still answer with a click. This holds such a
step back, whatever the model says. It can only hold a step back; it never causes one.

It goes by English words, like ``rules.py``, because the model is the one being checked and cannot be asked.
The two lists below are all of them. Words in another language, or ones that are missing here, limit
nothing: then only the model decides, as before.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .asking import asks_for_something
from .messages import Action
from .once import once
from .rules import plain

#: Asks where something is, or how it is done. Not "show" alone: "show the ruler" asks to do it.
_SHOWS = re.compile(
    r"\b(?:(?:show|tell) me (?:where|how)|where(?: is| are|'s| do i| can i| to find)|"
    r"how (?:do|can|could|would|should) i|how to|point (?:at|to|out)|help me find)\b"
)
#: Asks to do it after all: "okay, change it", "do it for me". Not after "to" or "I", as in
#: "where do I change it".
_DOES = re.compile(
    r"\b(?:do (?:it|that|this|so)|go ahead|for me|(?<!\bto )(?<!\bi )"
    r"(?:change|click|press|turn|switch|set|open|enable|disable|toggle|select|check|uncheck|tick|pick|choose|"
    r"use|make|fix|start|close|move|put) (?:it|that|this|them|those))\b"
)

#: What the model is told about a step that is not sent for such a request.
ONLY_SHOWN = (
    "the person only asked to be shown it, not to have it done. Answer with point, highlight or say, and "
    "change nothing until they ask you to do it"
)


@once
def _shows(text: str) -> bool | None:
    """Whether one sentence only asks to be shown something. ``None`` if it has no such words."""
    words = plain(text)
    asked = [found.end() for found in _SHOWS.finditer(words)]
    return _DOES.search(words, asked[-1]) is None if asked else None


@once
def _does(text: str) -> bool:
    return _DOES.search(plain(text)) is not None


def only_shows(said: Iterable[tuple[str, bool]]) -> bool:
    """Whether a request only asks to be shown something.

    ``said`` are its sentences, the oldest first, and whether each was typed. The newest one that asks for
    anything decides. A noise or a "thanks" after it changes nothing.
    """
    only = False
    for text, typed in said:
        shows = _shows(text)
        if shows is not None:
            only = shows
        elif only and (_does(text) or asks_for_something(text, typed=typed)):
            only = False
    return only


def may_go(action: Action) -> bool:
    """Whether a step changes nothing, so that it may go out for such a request: a drawing, or scrolling."""
    return action.draws or action.kind == "scroll"
