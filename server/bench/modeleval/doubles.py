"""Scripted models that know the cases, for ``--dry-run`` and the tests. They say nothing about a real one."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncGenerator, Callable

from maximus_server.controls import Controls
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT, quoted

from .cases import CaseSet, CheckCase

#: What a careless model writes: a step on something that nobody asked for.
ASTRAY = 'click 5 5 button "Other"'
Flaw = Callable[[int, str], str]


def key(conversation: Conversation) -> str:
    """Tells one question from every other: its words, its pictures and the names in them."""
    mark = hashlib.sha256()
    for message in conversation.messages[1:]:
        mark.update(message.role.encode())
        for part in message.parts:
            text = (
                part.data if isinstance(part, Picture) else part.text if isinstance(part, Controls) else part
            )
            mark.update(text if isinstance(text, bytes) else text.encode())
            mark.update(b"\0")
    return mark.hexdigest()


class KnowsCases:
    """Answers each question of a set with its accepted answer, whenever it is asked.

    ``flaw`` and ``check_flaw`` get the number of the question in the set and the right answer, and return
    what is written instead. ``first`` and ``per_piece`` are seconds on the loop's clock.
    """

    def __init__(
        self,
        cases: CaseSet,
        *,
        name: str = "scripted",
        first: float = 0.0,
        per_piece: float = 0.0,
        flaw: Flaw | None = None,
        check_flaw: Flaw | None = None,
    ) -> None:
        self.name = name
        questions = [q for case in cases.cases for q in case.questions]
        self._answers = {key(q.conversation): (n, q.answer) for n, q in enumerate(questions)}
        self._checks = cases.checks
        self._first, self._per_piece = first, per_piece
        self._flaw, self._check_flaw = flaw, check_flaw

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        if conversation.messages[0].text == CHECK_PROMPT:
            text = self._check(conversation)
        else:
            number, text = self._answers.get(key(conversation), (-1, "wait"))
            text = self._flaw(number, text) if self._flaw else text
        await asyncio.sleep(self._first)
        for at in range(0, len(text), 8):
            await asyncio.sleep(self._per_piece)
            yield text[at : at + 8]
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""

    def _check(self, conversation: Conversation) -> str:
        labels = [line[4:] for line in conversation.messages[-1].text.splitlines() if line.startswith("___ ")]
        found = self._which(conversation)
        if found is None:
            return "\n".join(f"unsure {label}" for label in labels)
        number, check = found
        truth = dict(check.truth)
        text = "\n".join(
            f"yes {label}" if truth.get(label) else f'no {label} "it did not"' for label in labels
        )
        return self._check_flaw(number, text) if self._check_flaw else text

    def _which(self, conversation: Conversation) -> tuple[int, CheckCase] | None:
        asked = conversation.messages[1]
        pictures = [part.data for part in asked.parts if isinstance(part, Picture)]
        for number, check in enumerate(self._checks):
            texts = (quoted(check.goal), *(f"[{name}] {text}" for name, text in check.steps))
            same = pictures[:2] == [check.before.data, check.after.data]
            if same and all(text in asked.text for text in texts):
                return number, check
        return None


def right(cases: CaseSet, *, name: str = "scripted-deep", first: float = 0.9) -> KnowsCases:
    """Always right, and slow."""
    return KnowsCases(cases, name=name, first=first, per_piece=0.02)


def _careless(number: int, answer: str) -> str:
    return "wait" if number % 5 == 1 else ASTRAY if number % 5 == 3 else answer


def _hasty(number: int, answer: str) -> str:
    labels = [line.split()[1] for line in answer.splitlines()]
    if number % 3 == 1:
        return "\n".join(f"unsure {label}" for label in labels)
    return "\n".join(f"yes {label}" for label in labels) if number % 3 == 2 else answer


def small(cases: CaseSet, *, name: str = "scripted-small", first: float = 0.2) -> KnowsCases:
    """Fast. It waits at every fifth question and goes astray at every fifth, and checks hastily."""
    return KnowsCases(cases, name=name, first=first, per_piece=0.005, flaw=_careless, check_flaw=_hasty)


__all__ = ["ASTRAY", "KnowsCases", "key", "right", "small"]
