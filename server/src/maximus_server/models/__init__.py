"""The action model behind a small interface, so that it can be replaced or scripted."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Iterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ..controls import Controls
from ..conversation import Conversation, Picture


class ModelError(RuntimeError):
    """The model could not answer. The text never repeats what was sent or received.

    ``tell`` is what the person reads about it, if there is something better to say than that the model
    cannot be reached. ``again`` is false if the same question would only fail again. ``after`` is how many
    seconds to wait before the next one.
    """

    def __init__(self, why: str, *, tell: str = "", again: bool = True, after: float = 0.0) -> None:
        super().__init__(why)
        self.tell, self.again, self.after = tell, again, after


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


@runtime_checkable
class PerSession(Protocol):
    """A model that keeps something for each session, such as what it has cost."""

    def for_session(self) -> ActionModel:
        """The same model for one more session."""
        ...

    def for_checks(self) -> ActionModel:
        """The same model and session, for looking whether steps have worked."""
        ...


@runtime_checkable
class ForReviews(Protocol):
    """A model that can think more for one kind of question than for the others."""

    def for_reviews(self, thinking: str) -> ActionModel:
        """The same model and session, for a look at how a request is going.

        ``thinking`` is how much it thinks then, one of :data:`~maximus_server.settings.THINKING`.
        """
        ...


@runtime_checkable
class ForThinking(Protocol):
    """A model that can think before some of its steps, and give their places as it always does."""

    def for_thinking(self, thinking: str) -> ActionModel:
        """The same model and session. ``thinking`` is one of :data:`~maximus_server.settings.THINKING`."""
        ...


#: Tells some hosted providers to remember a question up to here.
_MARK = {"cache_control": {"type": "ephemeral"}}


def as_openai(conversation: Conversation, *, marked: bool = False) -> Iterator[bytes]:
    """The conversation as a JSON list of OpenAI chat messages, in pieces. Each picture is one of its own.

    A question holds many megabytes of pictures, nearly all the same as in the last one. Written at once,
    they would hold up everybody on the server. ``marked`` puts a mark at the end of the rules and of the
    newest message.
    """
    ends = {0, len(conversation.messages) - 1} if marked else set()
    text = "["
    for number, message in enumerate(conversation.messages):
        text += f'{"," if number else ""}{{"role":{json.dumps(message.role)},"content":'
        mark = _MARK if number in ends else {}
        if all(isinstance(p, str) for p in message.parts):
            said = [{"type": "text", "text": message.text, **mark}] if mark else message.text
            text += json.dumps(said) + "}"
            continue
        for place, part in enumerate(message.parts):
            text += "," if place else "["
            more = mark if place == len(message.parts) - 1 else {}
            if isinstance(part, Picture):
                yield text.encode()
                yield part.json[:-1] + b"," + json.dumps(more).encode()[1:] if more else part.json
                text = ""
            else:
                words = part.text if isinstance(part, Controls) else part
                text += json.dumps({"type": "text", "text": words, **more})
        text += "]}"
    yield f"{text}]".encode()


__all__ = ["ActionModel", "End", "ForReviews", "ModelError", "PerSession", "TakesPattern", "as_openai"]
