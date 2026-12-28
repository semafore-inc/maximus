"""Takes older pictures out of a conversation, and leaves every word where it was.

A model server reuses its work on a question up to the first thing that differs from the last one. So this is
not done for each question, but once a few pictures have gathered. All from before the first of them stays the
same.
"""

from __future__ import annotations

import re
from collections.abc import Container, Iterable, Mapping

from .controls import Control, Controls
from .conversation import NOTHING_NEW, Conversation, Message, Part, Picture, Sharp
from .taken import Taken

#: What stays of a sharp view whose picture was taken out.
VIEW_GONE = "(this view is not kept any more)"

#: How ``briefing.py`` says what a word such as "this" was about. More may follow after a comma.
_POINTED = re.compile(r'"[^"]*" was said while the person pointed at -?\d+ -?\d+ in picture (\d+)(?:, .*)?')


def without(talk: Conversation, keep: Container[int]) -> Conversation:
    """The same conversation with only these pictures. The others leave an account of what they showed."""
    items = _names_in(talk)

    def shorter(part: Part) -> Part | None:
        if isinstance(part, Sharp) and part.number not in keep:
            return VIEW_GONE  # the picture of that number leaves the account of what it showed
        if isinstance(part, Picture) and part.number not in keep:
            return Taken(part.number, items.get(part.number, ()))
        if isinstance(part, Controls) and not isinstance(part, Taken) and part.number not in keep:
            return None
        return part

    return talk.with_messages(_changed(message, map(shorter, message.parts)) for message in talk.messages)


def accounts_of(talk: Conversation, numbers: Iterable[int]) -> tuple[Part, ...]:
    """What these pictures showed, for a conversation that has words about them and not the pictures."""
    items = _names_in(talk)
    return tuple(part for n in numbers for part in (f"picture {n}:", Taken(n, items.get(n, ()))))


def _names_in(talk: Conversation) -> Mapping[int, tuple[Control, ...]]:
    parts = (part for message in talk.messages for part in message.parts)
    return {part.number: part.items for part in parts if isinstance(part, Controls)}


def _changed(message: Message, parts: Iterable[Part | None]) -> Message:
    left = tuple(part for part in parts if part is not None)
    return Message(message.role, left or (NOTHING_NEW,))


def pointed_in(messages: Iterable[Message]) -> Mapping[int, tuple[str, ...]]:
    """The pictures that the person pointed at in these messages, each with the lines that say so."""
    found: dict[int, tuple[str, ...]] = {}
    lines = (p for one in messages if one.role == "user" for p in one.parts if isinstance(p, str))
    for line in lines:
        if match := _POINTED.fullmatch(line):
            number = int(match[1])
            found = {**found, number: tuple(dict.fromkeys((*found.get(number, ()), line)))}
    return found


def pictures_in(talk: Conversation) -> dict[int, Picture]:
    """The pictures that it still holds, by their numbers."""
    parts = (part for message in talk.messages for part in message.parts)
    return {part.number: part for part in parts if isinstance(part, Picture) and not isinstance(part, Sharp)}
