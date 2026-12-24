"""Where words come from. Any source that can report :class:`~maximus_server.joining.Part` can be plugged in.

``maximus.words`` messages, which every server accepts, carry speech recognised on the device or a test
script. For the microphone there are two sources. :class:`LiveSpeech` gives words while the person speaks, and
needs a newer semafore than 0.1.1. :class:`FinishedSpeech` gives text only once the person stops speaking.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

import semafore as sf

from . import newer
from .guests import Guests
from .joining import Part, PartState

#: The microphone's track. See the contract.
MIC = "mic"

Deliver = Callable[[sf.Context, Part], None]


class SpeechSource(Protocol):
    """Turns a session's microphone into words."""

    @property
    def live(self) -> bool:
        """Whether words arrive while the person is still speaking."""
        ...

    def options(self, deliver: Deliver) -> dict[str, Any]:
        """Options that the agent must be made with."""
        ...

    def attach(self, agent: sf.Agent, deliver: Deliver) -> None:
        """Registers with the agent, and calls ``deliver`` with each part, in order."""
        ...


class LiveSpeech:
    """Words while the person speaks, from any ``sf.models.StreamingTranscriber``."""

    live = True

    def __init__(self, transcriber: Any) -> None:
        """Raises :class:`~maximus_server.newer.NeedsNewerSemafore` if semafore has no live speech."""
        if not newer.HAS_LIVE_SPEECH:
            raise newer.NeedsNewerSemafore("live speech")
        self._transcriber = transcriber

    def options(self, deliver: Deliver) -> dict[str, Any]:
        """See :class:`SpeechSource`."""

        async def over(ctx: sf.Context, transcript: Any) -> bool:
            # semafore asks this only when it knows all of the speech, also across a gap.
            if transcript.track_id == MIC:
                deliver(ctx, _part(ctx, transcript, "over"))
            return False  # the runtime must not start a chat reply of its own

        return {"transcriber": self._transcriber, "speech_turns": over}

    def attach(self, agent: sf.Agent, deliver: Deliver) -> None:
        """See :class:`SpeechSource`."""

        async def on_words(ctx: sf.Context, change: Any) -> None:
            if (transcript := change.transcript) is not None:
                deliver(ctx, _part(ctx, transcript, state_of(transcript.state, transcript.reason)))

        # Every update counts: "latest" can miss the end of a sentence when the next one has begun.
        newer.on(agent, f"speech.{MIC}", keep="all")(on_words)


def state_of(state: str, reason: str | None) -> PartState:
    """What an update of semafore means for us. A state that we do not know is unfinished speech."""
    if state == "final":
        return "final"
    if state == "incomplete":
        return "gap" if reason in ("audio_stopped", "track_closed") else "lost"
    return "live"


def _part(ctx: sf.Context, transcript: Any, state: PartState) -> Part:
    # Word times are left out: they count from the start of the track, not on the device's clock.
    return Part(ctx.session_id, transcript.utterance, transcript.text, state)


class FinishedSpeech:
    """Speech to text with any semafore transcriber. Words arrive after each pause, not during speech."""

    live = False

    def __init__(self, transcribe: Callable[[sf.Utterance], object]) -> None:
        """``transcribe`` is the async method of a transcriber, such as ``sf.models.deepgram()``'s."""
        self._transcribe = transcribe

    def options(self, deliver: Deliver) -> dict[str, Any]:
        """See :class:`SpeechSource`."""
        return {}

    def attach(self, agent: sf.Agent, deliver: Deliver) -> None:
        """See :class:`SpeechSource`."""

        async def transcribe(ctx: sf.Context, utterance: sf.Utterance) -> None:
            guests: Guests | None = getattr(agent, "guests", None)
            if guests is not None and not guests.knows(ctx.session_id):
                return  # somebody went around the door. Their sound must not cost anything
            text = await self._transcribe(utterance)  # type: ignore[misc]
            if isinstance(text, str) and text.strip():
                deliver(ctx, Part(ctx.session_id, int(utterance.start * 1000), text, "final"))
            # Returning nothing keeps the runtime from starting a chat reply of its own.

        agent.transcriber(transcribe)
