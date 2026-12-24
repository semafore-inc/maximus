"""A model that follows a script, for tests and for trying the server without a GPU."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Iterable

from ..conversation import Conversation
from . import End, ModelError

Answer = str | ModelError | Callable[[Conversation], str]


class ScriptedModel:
    """Gives each answer in turn, then ``wait``. Delays are in seconds, on the loop's clock."""

    def __init__(
        self,
        answers: Iterable[Answer] = (),
        *,
        then: Answer = "wait",
        first: float = 0.0,
        per_piece: float = 0.0,
        piece_chars: int = 4,
        name: str = "scripted",
    ) -> None:
        self.name = name
        self._answers = list(answers)
        self._then = then
        self._first = first
        self._per_piece = per_piece
        self._chars = piece_chars
        self.asked: list[Conversation] = []
        self.warmed: list[Conversation] = []

    async def stream(
        self, conversation: Conversation, *, max_tokens: int
    ) -> AsyncIterator[str | End]:
        """The next answer in the script."""
        self.asked.append(conversation)
        answer = self._answers.pop(0) if self._answers else self._then
        await asyncio.sleep(self._first)
        if isinstance(answer, ModelError):
            raise answer
        text = answer if isinstance(answer, str) else answer(conversation)
        for at in range(0, len(text), self._chars):
            await asyncio.sleep(self._per_piece)
            yield text[at : at + self._chars]
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Remembers what it was asked to read."""
        self.warmed.append(conversation)
