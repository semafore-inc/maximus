"""Where words come from. Any source that can report :class:`~maximus_server.joining.Part` can be plugged in.

``maximus.words`` messages, which every server accepts, carry speech recognised on the device or a test
script. For the microphone there are two sources. :class:`LiveSpeech` gives words while the person speaks, and
needs a newer semafore than 0.1.1. :class:`FinishedSpeech` gives text only once the person stops speaking.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import aclosing
from typing import Any, Protocol

import semafore as sf

from . import newer
from .joining import Part, PartState
from .recognisers import Recogniser, RecogniserError, Spoken

log = logging.getLogger("maximus.speech")

#: The microphone's track. See the contract.
MIC = "mic"

Deliver = Callable[[sf.Context, Part], None]
#: Somebody began to speak: in which runtime session, the number of the part, and how many seconds ago. The
#: answer is whether they came in through the door. The sound of others must not reach a recogniser.
Began = Callable[[str, int, float], bool]
#: How long after the end of speech semafore notices it.
PAUSE_S = 0.5
#: The same for the beginning. Nobody speaks sooner after pressing Stop.
NOTICE_S = 0.3


#: How many of the last speeches to remember the time of, in all sessions together.
KEEP_TIMES = 200


class SoundClock:
    """When each sound was made, on the clock of the event loop.

    semafore counts the seconds of a track by its sound alone. The end of each piece was heard just before it
    arrived, so the piece that came quickest ties both together.
    """

    def __init__(self) -> None:
        self._ahead: dict[tuple[str, int], float] = {}

    def __len__(self) -> int:
        return len(self._ahead)

    def note(self, session_id: str, utterance: int, ahead: float) -> None:
        """Sound of this speech arrived ``ahead`` seconds after its place on the track."""
        key = (session_id, utterance)
        if key in self._ahead and self._ahead[key] <= ahead:
            return
        others = [(k, v) for k, v in self._ahead.items() if k != key]
        self._ahead = {**dict(others[-KEEP_TIMES + 1 :]), key: ahead}

    def place(self, session_id: str, utterance: int, words: Iterable[Any]) -> tuple[tuple[str, float], ...]:
        """Each word and when it began. Nothing if no sound of this speech was seen."""
        ahead = self._ahead.get((session_id, utterance))
        return () if ahead is None else tuple((word.text, word.start + ahead) for word in words)

    def follow(self, speech: Any) -> Any:
        """The same speech. Whoever reads it tells this clock when its sound came."""
        return _Followed(speech, self)


class _Followed:
    """An iterator like semafore's own, because a transcriber may ask for the pieces one by one."""

    def __init__(self, speech: Any, clock: SoundClock) -> None:
        self._speech, self._clock, self._pieces = speech, clock, aiter(speech)
        self._session = speech.context.session_id if speech.context is not None else ""
        self._bytes = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._speech, name)

    def __aiter__(self) -> _Followed:
        return self

    async def __anext__(self) -> bytes:
        piece: bytes = await anext(self._pieces)
        self._bytes += len(piece)
        at = self._speech.audio_start + self._bytes / 2 / self._speech.sample_rate
        self._clock.note(self._session, self._speech.utterance, asyncio.get_running_loop().time() - at)
        return piece


class SpeechSource(Protocol):
    """Turns a session's microphone into words."""

    @property
    def live(self) -> bool:
        """Whether words arrive while the person is still speaking."""
        ...

    @property
    def works(self) -> bool:
        """Whether a person who connects now can speak, as far as is known. If not, they are told to type."""
        ...

    def options(self, deliver: Deliver, began: Began) -> dict[str, Any]:
        """Options that the agent must be made with. For ``deliver`` and ``began`` see :meth:`attach`."""
        ...

    def attach(self, agent: sf.Agent, deliver: Deliver, began: Began) -> None:
        """Registers with the agent, and calls ``deliver`` with each part, in order.

        ``began`` is called as soon as somebody speaks, before there are words. Speech from before a Stop can
        only be told from later speech by that.
        """
        ...


class LiveSpeech:
    """Words while the person speaks, from any ``sf.models.StreamingTranscriber``."""

    live = True

    def __init__(self, transcriber: Any, *, works: Callable[[], bool] = lambda: True) -> None:
        """Raises :class:`~maximus_server.newer.NeedsNewerSemafore` if semafore has no live speech."""
        if not newer.HAS_LIVE_SPEECH:
            raise newer.NeedsNewerSemafore("live speech")
        self._transcriber, self._works = transcriber, works
        self._clock = SoundClock()

    @property
    def works(self) -> bool:
        """See :class:`SpeechSource`."""
        return self._works()

    def options(self, deliver: Deliver, began: Began) -> dict[str, Any]:
        """See :class:`SpeechSource`."""

        async def over(ctx: sf.Context, transcript: Any) -> bool:
            # semafore asks this only when it knows all of the speech, also across a gap.
            if transcript.track_id == MIC:
                deliver(ctx, self._part(ctx, transcript, "over"))
            return False  # the runtime must not start a chat reply of its own

        return {"transcriber": _that_tells(self._transcriber, began, self._clock), "speech_turns": over}

    def attach(self, agent: sf.Agent, deliver: Deliver, began: Began) -> None:
        """See :class:`SpeechSource`."""

        async def on_words(ctx: sf.Context, change: Any) -> None:
            if (transcript := change.transcript) is not None:
                state = state_of(transcript.state, transcript.reason)
                deliver(ctx, self._part(ctx, transcript, state))

        # Every update counts: "latest" can miss the end of a sentence when the next one has begun.
        newer.on(agent, f"speech.{MIC}", keep="all")(on_words)

    def _part(self, ctx: sf.Context, transcript: Any, state: PartState) -> Part:
        words = self._clock.place(ctx.session_id, transcript.utterance, getattr(transcript, "words", ()))
        return Part(ctx.session_id, transcript.utterance, transcript.text, state, words)


async def _nothing() -> AsyncIterator[Any]:
    """No words."""
    return
    yield


def _that_tells(transcriber: Any, began: Began, clock: SoundClock) -> Any:
    """The same transcriber, which also says when somebody begins to speak: semafore calls it then."""

    class Telling(vars(sf.models)["StreamingTranscriber"]):  # type: ignore[misc]
        name, sample_rate = transcriber.name, transcriber.sample_rate

        def stream(self, speech: Any) -> AsyncIterator[Any]:
            who = speech.context.session_id if speech.context is not None else ""
            if speech.track_id != MIC or not began(who, speech.utterance, NOTICE_S):
                return _nothing()
            heard: AsyncIterator[Any] = transcriber.stream(clock.follow(speech))
            return heard

    return Telling()


def transcriber_of(recogniser: Recogniser) -> Any:
    """The recogniser as semafore wants it. Raises like :class:`LiveSpeech` if semafore has no live speech."""
    if not newer.HAS_LIVE_SPEECH:
        raise newer.NeedsNewerSemafore("live speech")
    base = vars(sf.models)["StreamingTranscriber"]  # the released semafore has no such class
    return type("RecognisedSpeech", (_Recognised, base), {})(recogniser)


class _Recognised:
    def __init__(self, recogniser: Recogniser) -> None:
        self.name = recogniser.name
        self.sample_rate = recogniser.sample_rate
        self._recogniser = recogniser

    async def stream(self, speech: Any) -> AsyncIterator[Any]:
        heard, timed = vars(sf.models)["Heard"], vars(sf.models)["Word"]
        try:
            async with aclosing(self._recogniser.hear(speech)) as texts:
                async for said in texts:  # once this ends, semafore takes the last one as settled
                    if isinstance(said, Spoken):
                        # From the start of this speech, as here. semafore adds its place on the track.
                        yield heard(pending=said.text, words=tuple(timed(*word) for word in said.words))
                    else:
                        yield heard(pending=said)
        except RecogniserError as error:
            log.warning("speech was lost: %s", error)
            raise  # semafore then reports words without an end, and nothing is done with those


def state_of(state: str, reason: str | None) -> PartState:
    """What an update of semafore means for us. A state that we do not know is unfinished speech."""
    if state == "final":
        return "final"
    if state == "incomplete":
        return "gap" if reason in ("audio_stopped", "track_closed") else "lost"
    return "live"


class FinishedSpeech:
    """Speech to text with any semafore transcriber. Words arrive after each pause, not during speech."""

    live = False
    works = True

    def __init__(self, transcribe: Callable[[sf.Utterance], object]) -> None:
        """``transcribe`` is the async method of a transcriber, such as ``sf.models.deepgram()``'s."""
        self._transcribe = transcribe

    def options(self, deliver: Deliver, began: Began) -> dict[str, Any]:
        """See :class:`SpeechSource`."""
        return {}

    def attach(self, agent: sf.Agent, deliver: Deliver, began: Began) -> None:
        """See :class:`SpeechSource`."""

        async def transcribe(ctx: sf.Context, utterance: sf.Utterance) -> None:
            number = int(utterance.start * 1000)
            if not began(ctx.session_id, number, utterance.duration + PAUSE_S):
                return
            text = await self._transcribe(utterance)  # type: ignore[misc]
            if isinstance(text, str) and text.strip():
                deliver(ctx, Part(ctx.session_id, number, text, "final"))
            # Returning nothing keeps the runtime from starting a chat reply of its own.

        agent.transcriber(transcribe)
