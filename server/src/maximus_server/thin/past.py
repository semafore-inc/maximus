"""What stays known of the requests before this one.

Each question to the model stands alone. So without this, "do the same for June" or "send that sheet to Kim"
meant nothing as soon as the request before was over. It holds words only, in memory, and "Forget everything"
empties it. It gives no permission: what may be done goes by the words of the request that is going on.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ..prompt import quoted
from .request import Request

#: So many requests are remembered, with so much of each text and so many of the notes.
KEEP_PAST = 5
MAX_ASKED, MAX_TOLD, MAX_NOTES = 600, 300, 4
HEAD = "Earlier requests, the oldest first. They are over, and are only for you to know:"


@dataclass(frozen=True)
class Past:
    """A request that is over."""

    id: str
    asked: str
    finished: bool
    told: str = ""  #: What the person was told last.
    noted: tuple[str, ...] = ()


def with_one_more(
    past: Sequence[Past], request: Request, *, finished: bool, told: str = ""
) -> tuple[Past, ...]:
    """With this request as the newest. Without words, or a second time, it is not new."""
    if not request.sentences or any(one.id == request.id for one in past):
        return tuple(past)
    replies = [one.action.text for one in request.steps if one.action.kind == "note" and one.action.text]
    new = Past(
        request.id,
        _short(request.text, MAX_ASKED),
        finished,
        _short(told or (replies[-1] if replies else ""), MAX_TOLD),
        tuple(_short(one, MAX_TOLD) for one in request.kept[-MAX_NOTES:]),
    )
    return (*past, new)[-KEEP_PAST:]


def told_of(past: Iterable[Past]) -> list[str]:
    """The lines about them for the model. All words are in quotes, because the screen may have given some."""
    lines = [_line(one) for one in past]
    return [HEAD, *lines] if lines else []


def _line(one: Past) -> str:
    told = f" You told them {quoted(one.told)}." if one.told else ""
    noted = "".join(f" You noted {quoted(note)}." for note in one.noted)
    return f"- {quoted(one.asked)}: {'finished' if one.finished else 'not finished'}.{told}{noted}"


def _short(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[:most]}…"
