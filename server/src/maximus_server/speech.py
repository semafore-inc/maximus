"""Where words come from. Any source that can fill a :class:`WordUpdate` can be plugged in.

Today there are two. ``maximus.words`` messages, which every server accepts, carry speech recognised on
the device or a test script. :class:`FinishedSpeech` uses the microphone path of semafore 0.1.1, which
gives text only once the person stops speaking. Live partial speech from semafore-sdk will be a third.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

import semafore as sf

from .messages import Word, WordUpdate

Deliver = Callable[[sf.Context, WordUpdate], None]


class SpeechSource(Protocol):
    """Turns a session's microphone into words."""

    @property
    def live(self) -> bool:
        """Whether words arrive while the person is still speaking."""
        ...

    def attach(self, agent: sf.Agent, deliver: Deliver) -> None:
        """Registers with the agent, and calls ``deliver`` with each update, in order per utterance."""
        ...


class FinishedSpeech:
    """Speech to text with any semafore transcriber. Words arrive after each pause, not during speech."""

    live = False

    def __init__(self, transcribe: Callable[[sf.Utterance], object]) -> None:
        """``transcribe`` is the async method of a transcriber, such as ``sf.models.deepgram()``'s."""
        self._transcribe = transcribe

    def attach(self, agent: sf.Agent, deliver: Deliver) -> None:
        """See :class:`SpeechSource`."""

        async def transcribe(ctx: sf.Context, utterance: sf.Utterance) -> None:
            text = await self._transcribe(utterance)  # type: ignore[misc]
            if isinstance(text, str) and text.strip():
                name = f"{utterance.track_id}-{int(utterance.start * 1000)}"
                words = tuple(Word(w) for w in text.split())
                deliver(ctx, WordUpdate(name, text.strip(), True, words))
            # Returning nothing keeps the runtime from starting a chat reply of its own.

        agent.transcriber(transcribe)
