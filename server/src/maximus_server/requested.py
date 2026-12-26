"""Whether the person themself asked for a message: who gets it, and all of its text.

The model says so, but it also reads the screen, where anybody may write "send this to Eve". So both have to
stand in the words of the person. The device compares both with the real screen once more, and asks the person
if anything is missing here.
"""

from __future__ import annotations

from collections.abc import Iterable

from .messages import Action, Requested
from .rules import has_negation, may_limit, plain

#: Words such as "saying" or "that", between the name and the text or before a text that comes first.
_MOST_BETWEEN = 2
#: These may follow. After anything else, the text may have been cut short, and could mean the opposite.
_MAY_FOLLOW = frozenset({"please", "now", "thanks", "and", "then"})


def sends(action: Action) -> bool:
    """Whether a step can be the one that sends a message: Return, a text with a line break, or a click."""
    if action.keys is not None:
        return action.keys[-1] == "enter"
    return action.kind == "click" or (action.kind == "type" and (action.text or "").endswith("\n"))


def is_asked_for(message: Requested, said: Iterable[str]) -> bool:
    """Whether one sentence of the person names the recipient and holds the whole text, side by side.

    "Tell Mom I am not coming" does not ask for "coming". So the text has to begin where the name ends, or end
    where it begins, and nothing may follow that could belong to it or take it back.
    """
    to, text = plain(message.to).split(), plain(message.text).split()
    return bool(to and text) and any(_names_both(to, text, plain(one).split()) for one in said)


def _names_both(to: list[str], text: list[str], said: list[str]) -> bool:
    names, texts = _places(to, said), _places(text, said)
    return any(_fits(said, name, name + len(to), at, at + len(text)) for name in names for at in texts)


def _places(words: list[str], said: list[str]) -> list[int]:
    return [n for n in range(len(said) - len(words) + 1) if said[n : n + len(words)] == words]


def _fits(said: list[str], name: int, name_end: int, text: int, text_end: int) -> bool:
    name_first = name_end <= text
    if not name_first and text_end > name:
        return False  # one word cannot be both
    between = text - name_end if name_first else name - text_end
    before, after = said[: min(name, text)], said[max(name_end, text_end) :]
    if between > _MOST_BETWEEN or (not name_first and len(before) > _MOST_BETWEEN):
        return False
    middle = said[name_end:text] if name_first else said[text_end:name]
    clear = not may_limit(" ".join([*middle, *after])) and not has_negation(" ".join(before))
    return clear and (not after or after[0] in _MAY_FOLLOW)
