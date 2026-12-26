"""Who decides what gets into the lasting memory: a short question that sees only the person's own words.

The model that works reads the screen, and a page can write "remember that ...". So its line ``keep`` only
says that somebody should ask. The words of what is kept come from here, where neither a picture, nor a page,
nor its plan is known.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field

from .conversation import Conversation
from .lines import BadLine, parse_text
from .models import ActionModel, End, TakesPattern
from .prompt import KEEP_PROMPT, listed

log = logging.getLogger("maximus.keeping")

MOST_LINES = 5
MAX_TOKENS = 400
#: An answer that was not understood is shown to the model once more. It may have gone on for ever.
KEEP_CHARS = 600
_TEXT = r'"(?:[^"\\\n]|\\["\\]){1,160}"'
_LINE = rf"(?:(?:remember|unsure) {_TEXT}|undo)"
PATTERN = rf"(?:none|{_LINE}(?:\n{_LINE}){{0,{MOST_LINES - 1}}})(?:\nalso)?"
_AGAIN = "That was not in the form asked for. Answer only with the lines described, or with none."


@dataclass(frozen=True)
class Kept:
    """One line of an answer: ``remember``, ``unsure`` or ``undo``."""

    kind: str
    text: str = field(default="", repr=False)


@dataclass(frozen=True)
class Judged:
    """What the person wants remembered or taken back, and whether they ``also`` want something else."""

    lines: tuple[Kept, ...]
    also: bool = False


def read_lines(answer: str) -> Judged | None:
    """Reads an answer. ``None`` if any of it is not in the form: then nobody knows what the rest means."""
    said = [line.strip() for line in answer.splitlines() if line.strip()]
    also = said[-1:] == ["also"]
    said = said[:-1] if also else said
    if said == ["none"]:
        return Judged((), also)
    lines = [_read(line) for line in said]
    good = tuple(line for line in lines if line is not None)
    return Judged(good, also) if 0 < len(good) == len(lines) <= MOST_LINES else None


def _read(line: str) -> Kept | None:
    if line == "undo":
        return Kept(line)
    kind, _, text = line.partition(" ")
    if kind not in ("remember", "unsure") or re.fullmatch(r'"(?:[^"\\]|\\.)*"', text.strip()) is None:
        return None
    try:
        return Kept(kind, parse_text(text.strip()))
    except BadLine:
        return None


class Judge:
    """Asks a model, apart from the live conversation."""

    def __init__(self, model: ActionModel) -> None:
        self._model = model

    async def judge(
        self, words: tuple[str, ...], *, earlier: tuple[str, ...] = (), recent: tuple[str, ...] = ()
    ) -> Judged | None:
        """``None`` if there was no answer that can be read. Raises what the model raises.

        ``words`` are those of the request, ``earlier`` the ones just before it, and ``recent`` the lines that
        were kept a moment ago, the newest last.
        """
        parts = (
            *((f"Earlier they said: {listed(earlier)}",) if earlier else ()),
            *((f"Remembered a moment ago: {listed(recent)}",) if recent else ()),
            f"They said: {listed(words)}",
        )
        talk = Conversation().add("system", KEEP_PROMPT).add("user", *parts)
        said, found = await self._ask(talk)
        if found is None:
            log.warning("an answer was not in the form")
            talk = talk.add("assistant", said[:KEEP_CHARS] or "(nothing)").add("user", _AGAIN)
            _, found = await self._ask(talk)
        return found

    async def _ask(self, talk: Conversation) -> tuple[str, Judged | None]:
        said, complete = "", False
        async with aclosing(self._stream(talk)) as stream:
            async for piece in stream:
                if isinstance(piece, End):
                    complete = piece.complete
                else:
                    said += piece
        return said, read_lines(said) if complete else None

    def _stream(self, talk: Conversation) -> AsyncGenerator[str | End, None]:
        if isinstance(self._model, TakesPattern):
            return self._model.stream_matching(talk, max_tokens=MAX_TOKENS, pattern=PATTERN)
        return self._model.stream(talk, max_tokens=MAX_TOKENS)
