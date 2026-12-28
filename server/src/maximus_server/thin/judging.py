"""Asks beside the work what words mean, one quick question for each sentence."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass

from .. import text_log
from ..conversation import Conversation
from ..models import ActionModel, End
from . import addressed, meaning
from .addressed import JUDGE_S, JUDGE_TOKENS, Scene
from .meaning import MEANING_TOKENS, UNKNOWN, Understood

log = logging.getLogger("maximus.thin")

#: So long may it think about words that can be meant in two ways.
THINK_S = 7.0


@dataclass(frozen=True)
class Asked:
    """A question, and how its answer is read. ``model`` is another one than usual, to think longer."""

    question: Conversation
    read: Callable[[str], Understood]
    tokens: int
    limit: float = JUDGE_S
    model: ActionModel | None = None


def about(scene: Scene, *, thinker: ActionModel | None = None) -> Asked:
    """The question for these words. Without any task there is only one thing to know: who they are for."""
    if not (scene.task or scene.others or scene.maybe):
        return Asked(addressed.question_about(scene), _for_whom, JUDGE_TOKENS)
    limit = THINK_S if thinker is not None else JUDGE_S
    return Asked(meaning.question_about(scene), meaning.read, MEANING_TOKENS, limit, thinker)


def _for_whom(text: str) -> Understood:
    return Understood(addressed.read(text))


class Addressee:
    """Asks for each sentence, several at a time, and says what came of it."""

    def __init__(self, model: ActionModel) -> None:
        self._model = model
        self._asked: dict[str, asyncio.Task[None]] = {}

    @property
    def open(self) -> frozenset[str]:
        """The sentences that nobody has judged yet."""
        return frozenset(self._asked)

    def ask(self, name: str, asked: Asked, then: Callable[[Understood], None]) -> None:
        """Asks about this sentence. ``then`` hears the answer, unless it is asked anew or forgotten."""
        self.drop(name)
        self._asked[name] = asyncio.get_running_loop().create_task(self._judge(name, asked, then))

    def drop(self, name: str) -> None:
        """Its answer is not needed any more."""
        if (task := self._asked.pop(name, None)) is not None:
            task.cancel()

    def forget(self) -> None:
        """None of the answers is needed any more."""
        for name in tuple(self._asked):
            self.drop(name)

    async def _judge(self, name: str, asked: Asked, then: Callable[[Understood], None]) -> None:
        clock = asyncio.get_running_loop().time
        began, text, found = clock(), "", UNKNOWN
        model = asked.model or self._model
        try:
            async with (
                asyncio.timeout(asked.limit),
                aclosing(model.stream(asked.question, max_tokens=asked.tokens)) as pieces,
            ):
                async for piece in pieces:
                    if not isinstance(piece, End):
                        text += piece
            found = asked.read(text)
        except Exception as error:  # whatever it is, the work must not wait for ever
            log.info("nobody could say what the words mean (%s)", type(error).__name__)
        text_log.wrote(f"words: {text}")
        does = f" ({found.does.value})" if found.does is not None else ""
        log.info("the words were for: %s%s, after %.0f ms", found.meant.value, does, (clock() - began) * 1000)
        self._asked.pop(name, None)
        then(found)
