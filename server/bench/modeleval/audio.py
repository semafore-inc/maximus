"""EXTENSION POINT: models that hear the person instead of reading a transcript.

Nothing here talks to a real model. To compare one:

1. Write a class with ``name``, ``warm`` and :meth:`TakesAudio.stream_heard` that sends the conversation and
   the clips to it, and gives back the answer in pieces and then one
   :class:`~maximus_server.models.End`, as every :class:`~maximus_server.models.ActionModel` does. Its
   answer is in the same line format (``server/LINE_FORMAT.md``).
2. Give the questions of the case set their sound (``"audio"`` in ``cases.json``, see ``README.md``). The
   set that is shipped has none: nobody was recorded.
3. Hand the model to :func:`bench.modeleval.run.run_model`. It asks through ``stream_heard`` every question
   that has sound, with the words taken out (:func:`without_words`), and leaves out and counts the others.

Everything else is the same as for a model that reads: the pictures, the names of the controls, the accepted
steps, the times and the report. So the two kinds stand in one table.
"""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from maximus_server.conversation import Conversation, Message
from maximus_server.models import End
from maximus_server.models.scripted import Answer, ScriptedModel

#: The lines in which the session gives the person's words. See ``briefing.py`` in the server.
_WORDS = re.compile(
    r"(typed: |heard (more |instead )?\((finished|still speaking)\): |All of that sentence: |request: |"
    r"The request now \((finished|still speaking)\): )"
)
HEARD = "(the person's words are in the sound)"


@dataclass(frozen=True)
class Clip:
    """What the person said up to a question, as sound. One clip for each sentence, the oldest first."""

    media_type: str  #: Such as ``audio/wav``.
    data: bytes = field(repr=False)


@runtime_checkable
class TakesAudio(Protocol):
    """A model that is given sound. It is asked this way instead of ``stream``."""

    @property
    def name(self) -> str:
        """Which model it is, for the report."""
        ...

    def stream_heard(
        self, conversation: Conversation, clips: Sequence[Clip], *, max_tokens: int
    ) -> AsyncGenerator[str | End, None]:
        """The answer as it is written, then one :class:`End`.

        ``conversation`` is what the session would send, without the person's words: the rules, the pictures,
        the names of the controls, the earlier answers and what became of them.
        """
        ...


def without_words(conversation: Conversation) -> Conversation:
    """The same conversation without what the person said or wrote. The first message is not touched."""
    first, *rest = conversation.messages
    kept = []
    for message in rest:
        if message.role != "user":
            kept.append(message)
            continue
        parts = tuple(_quiet(p) if isinstance(p, str) else p for p in message.parts)
        kept.append(Message(message.role, tuple(p for p in parts if p != "") or (HEARD,)))
    return Conversation((first, *kept))


def _quiet(text: str) -> str:
    """A text of the session without the lines that give words. A shortened conversation has them inside."""
    return "\n".join(line for line in text.split("\n") if not _WORDS.match(line))


class ScriptedAudioModel(ScriptedModel):
    """A test double that hears: it follows a script, and remembers what it was given."""

    def __init__(
        self, answers: Iterable[Answer] = (), *, name: str = "scripted, hears", **more: float
    ) -> None:
        super().__init__(answers, name=name, **more)  # type: ignore[arg-type]
        self.heard: list[tuple[Conversation, tuple[Clip, ...]]] = []

    async def stream_heard(
        self, conversation: Conversation, clips: Sequence[Clip], *, max_tokens: int
    ) -> AsyncGenerator[str | End, None]:
        """The next answer in the script."""
        self.heard.append((conversation, tuple(clips)))
        asked = len(self.asked)
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            yield piece
        del self.asked[asked:]  # ``asked`` is for questions with a transcript


__all__ = ["Clip", "ScriptedAudioModel", "TakesAudio", "without_words"]
