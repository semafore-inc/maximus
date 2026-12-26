"""Two kinds of help for a model, to see what each is worth. The server gives it the first one by itself.

:class:`Names` tells it what the computer itself knows about the controls, or only a share of that.
:class:`Pair` lets a second model judge, take over after a failure, and answer again when the first one wants
to do something serious.
"""

from __future__ import annotations

import re
import zlib
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import replace

from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation, Message, Part, Picture
from maximus_server.lines import BadLine, parse_line
from maximus_server.models import ActionModel, End, TakesPattern
from maximus_server.prompt import CHECK_PROMPT, quoted

from .world import STAKE_KEYS, App, Item, State

#: Something went wrong in the turn before: a step failed, missed its control, or could not be read.
_FAILED = re.compile(r"^(?:check: |\w+ stale: |\d+ line\(s\) were not in the format)", re.MULTILINE)
#: How the steps of a live case went, oldest first. Only the last one says how things are now.
_LIVE_STEP = re.compile(r"^.+, [\d.]+ s ago: (\w+)$", re.MULTILINE)
#: As in the Mac app's own rules, which ask the person before such a step.
SERIOUS = frozenset({
    "clear", "send", "submit", "post", "publish", "buy", "purchase", "pay", "order", "checkout",
    "share", "invite", "delete", "remove", "empty", "discard", "erase", "senden", "kaufen", "löschen",
    "teilen", "verwerfen", "enviar", "comprar", "eliminar", "envoyer", "acheter", "supprimer",
})  # fmt: skip


class Names:
    """Adds the names and places of the controls to each picture. ``share`` of them are known, from 0 to 1."""

    def __init__(self, model: ActionModel, app: App, frames: Mapping[int, State], share: float) -> None:
        self.name = model.name
        self._model, self._app, self._frames, self._share = model, app, frames, share

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        async with aclosing(self._model.stream(self._told(conversation), max_tokens=max_tokens)) as pieces:
            async for piece in pieces:
                yield piece

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._model.warm(self._told(conversation))

    def _told(self, conversation: Conversation) -> Conversation:
        if _is_check(conversation):
            return conversation
        return Conversation(tuple(map(self._with_names, conversation.messages)))

    def _with_names(self, message: Message) -> Message:
        parts: list[Part] = []
        for part in message.parts:
            parts.append(part)
            if isinstance(part, Picture) and part.number in self._frames:
                parts.append(self._listed(part.number))
        return replace(message, parts=tuple(parts))

    def _known(self, number: int) -> list[Item]:
        shown = self._app.view(self._frames[number])
        return [
            i for i in shown if i.role != "text" and zlib.crc32(i.label.encode()) % 100 < self._share * 100
        ]

    def _listed(self, number: int) -> Part:
        known = self._known(number)
        lines = (f"{i.role} {quoted(i.label)} at {i.center[0]} {i.center[1]}" for i in known)
        return "\n".join((f"controls in picture {number}, some may be missing:", *lines))


class NamesAsServed(Names):
    """The same in the server's own form, whose places its client can turn into pixels."""

    def _listed(self, number: int) -> Part:
        return Controls(number, tuple(Control(i.label, i.role, *i.center) for i in self._known(number)))


class NamesHeld(Names):
    """The same for a model that can be held to a pattern."""

    def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.TakesPattern`."""
        return self._model.stream_matching(  # type: ignore[attr-defined, no-any-return]
            self._told(conversation), max_tokens=max_tokens, pattern=pattern
        )


def knowing(model: ActionModel, app: App, frames: Mapping[int, State], share: float) -> ActionModel:
    """The model, with names when there are any."""
    if not share:
        return model
    return (NamesHeld if isinstance(model, TakesPattern) else Names)(model, app, frames, share)


class Pair:
    """The first model acts. The second one answers when it matters."""

    def __init__(self, first: ActionModel, second: ActionModel) -> None:
        self.name = f"{first.name} with {second.name}"
        self._first, self._second = first, second
        self.why: tuple[str, ...] = ()  #: For each answer, who gave it: ``first``, or why the second one did.

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        why = _why_second(conversation)
        if not why:
            said = [p async for p in self._first.stream(conversation, max_tokens=max_tokens)]
            if not serious("".join(p for p in said if isinstance(p, str))):
                self.why = (*self.why, "first")
                for piece in said:
                    yield piece
                return
            why = "serious"
        self.why = (*self.why, why)
        async with aclosing(self._second.stream(conversation, max_tokens=max_tokens)) as pieces:
            async for piece in pieces:
                yield piece

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._first.warm(conversation)


def _is_check(conversation: Conversation) -> bool:
    return conversation.messages[0].text == CHECK_PROMPT


def _why_second(conversation: Conversation) -> str:
    if _is_check(conversation):
        return "check"
    text = conversation.messages[-1].text
    missed = _LIVE_STEP.findall(text)[-1:] not in ([], ["done"])
    return "failed" if missed or _FAILED.search(text) else ""


def serious(answer: str) -> bool:
    """Whether a step in it sends, buys, shares or destroys something, going by its label."""
    return any(map(_serious_line, answer.splitlines()))


def _serious_line(line: str) -> bool:
    try:
        action = parse_line(line).action
    except BadLine:
        return False
    if action is None:
        return False
    label = action.target.label if action.target and action.kind != "type" else ""
    return "+".join(action.keys or ()) in STAKE_KEYS or not SERIOUS.isdisjoint(label.lower().split())
