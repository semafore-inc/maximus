"""The action model behind a small interface, so that it can be replaced or scripted."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from ..conversation import Conversation, Message, Picture


class ModelError(RuntimeError):
    """The model could not answer. The text never repeats what was sent or received."""


@dataclass(frozen=True)
class End:
    """The end of an answer. ``complete`` is false when it was cut off."""

    complete: bool
    prompt_tokens: int | None = None
    cached_tokens: int | None = None
    output_tokens: int | None = None
    thought: bool = False


class ActionModel(Protocol):
    """Anything that can continue a conversation, piece by piece."""

    @property
    def name(self) -> str:
        """Which model it is, for logs and results."""
        ...

    def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """The answer as it is written, then one :class:`End`. Closing the iterator stops the model."""
        ...

    async def warm(self, conversation: Conversation) -> None:
        """Lets the model server read a conversation before it is needed."""
        ...


@runtime_checkable
class TakesPattern(Protocol):
    """A model that can be held to a form. Not every model server can do that."""

    def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        """As ``stream``, but the answer can only be what this regular expression matches."""
        ...


def as_openai(conversation: Conversation) -> list[dict[str, Any]]:
    """The conversation as OpenAI chat messages."""
    return [_message(m) for m in conversation.messages]


def _message(message: Message) -> dict[str, Any]:
    if all(isinstance(p, str) for p in message.parts):
        return {"role": message.role, "content": message.text}
    parts = [
        {"type": "image_url", "image_url": {"url": p.url}}
        if isinstance(p, Picture)
        else {"type": "text", "text": p}
        for p in message.parts
    ]
    return {"role": message.role, "content": parts}


__all__ = ["ActionModel", "End", "ModelError", "TakesPattern", "as_openai"]
