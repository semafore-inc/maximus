"""A made-up model that knows what to do. It proves that an errand can be done, and nothing about models."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator

from maximus_server.conversation import Conversation
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT

from .play import PersonsMac

_POINTER = frozenset({"click", "double", "right"})


class Knows:
    """Gives the steps in ``Errand.right``, one for each new picture.

    A step names a thing as the app does: ``right m4``, ``click menu Edit``, ``show file 4``. Others are
    written without quotes: ``type See you``, ``ask Which one?``, ``key cmd+a``, ``open Mail``, ``clear``,
    ``say Yes``.
    """

    name = "knows"

    def __init__(self, mac: PersonsMac) -> None:
        self._mac = mac
        self._turn, self._next = 0, 0
        self._done: int | None = None  #: How many steps were carried out when it gave its last one.

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        checking = conversation.messages[0].text == CHECK_PROMPT
        text = self._check(conversation) if checking else self._answer()
        await asyncio.sleep(0.2)
        yield text
        yield End(True, output_tokens=len(text) // 4 + 1)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""

    def _check(self, conversation: Conversation) -> str:
        asked = conversation.messages[-1].text.splitlines()
        return "\n".join(f"yes {line[4:]}" for line in asked if line.startswith("___ "))

    def _answer(self) -> str:
        if self._mac.talks:
            return "wait"
        if self._turn != self._mac.spoken:
            self._turn, self._next, self._done = self._mac.spoken, 0, None
        steps = self._mac.plan.right[self._turn - 1]
        if self._done == len(self._mac.done):
            return self._line(steps[self._next - 1])  # it was held back, as one that repeats another
        if self._next >= len(steps):
            return "done"
        before = ""
        while steps[self._next].startswith("clear"):
            before, self._next = f"{before}{steps[self._next]}\n", self._next + 1
        step = steps[self._next]
        self._next += 1
        self._done = None if step.split()[0] in ("ask", "say", "show") else len(self._mac.done)
        return before + self._line(step)

    def _line(self, step: str) -> str:
        verb, _, rest = step.partition(" ")
        if verb in _POINTER or verb == "show":
            things = self._mac.desk.view(self._mac.state)
            thing = next(t for t in things if t.key == rest)
            if verb == "show":
                return f'highlight {thing.x} {thing.y} {thing.w} {thing.h} "Here"\ndone'
            x, y = thing.center
            return f"{verb} {x} {y} {thing.role} {json.dumps(thing.label)}"
        if verb == "type":
            return f'type field "Text" {json.dumps(rest)}'
        return (
            step
            if verb in ("key", "clear")
            else f"{verb} {json.dumps(rest)}" + ("\ndone" if verb == "say" else "")
        )
