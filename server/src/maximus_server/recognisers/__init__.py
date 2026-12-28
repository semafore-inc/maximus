"""Speech to text while a person speaks, behind one small interface.

To add a provider, write a class with what :class:`Recogniser` asks for and add it to :data:`PROVIDERS`. It
needs to know nothing about sessions, turns or semafore.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol

from ..models.profile import read_live
from ..settings import BadSettings, SpeechSettings


class RecogniserError(RuntimeError):
    """There will be no complete text. The message never repeats what was said, sent or received."""


@dataclass(frozen=True)
class Spoken:
    """Text whose words have their times, so that "this one" can be matched to the pointer."""

    text: str
    #: Each word of ``text.split()``, when it began and when it ended, in seconds from the start of the sound.
    words: tuple[tuple[str, float, float], ...] = ()


class Recogniser(Protocol):
    """Turns the sound of one utterance into text."""

    @property
    def name(self) -> str:
        """Which one it is, for the log."""
        ...

    @property
    def sample_rate(self) -> int:
        """Of the sound that it takes, in Hz."""
        ...

    def hear(self, sound: AsyncIterable[bytes]) -> AsyncGenerator[str | Spoken, None]:
        """The whole text so far, each time that it changes. The last one is final.

        ``sound`` is mono 16-bit PCM and ends with the speech. Calls may overlap. It must raise
        :class:`RecogniserError` if it cannot tell how the speech ended, because words without their end may
        lack a "but do not". Closing the iterator stops the work.
        """
        ...


def _vllm(settings: SpeechSettings) -> Recogniser:
    from .vllm import VllmRecogniser

    if settings.model is None:
        raise BadSettings("set MAXIMUS_SPEECH_MODEL to the name of the speech model, as its server knows it")
    return VllmRecogniser(settings.model, settings.url, key=settings.key, beside=settings.beside)


def _nemo(settings: SpeechSettings) -> Recogniser:
    from .nemo import NemoRecogniser

    return NemoRecogniser(settings.model or "unnamed", settings.url, key=settings.key, beside=settings.beside)


#: What ``MAXIMUS_SPEECH_PROVIDER`` can be, or ``live.provider`` in the file of a speech model.
PROVIDERS: Mapping[str, Callable[[SpeechSettings], Recogniser]] = MappingProxyType(
    {"nemo": _nemo, "vllm": _vllm}
)


def recogniser_from(settings: SpeechSettings) -> Recogniser:
    """The recogniser that the operator chose."""
    provider, where = settings.provider, "MAXIMUS_SPEECH_PROVIDER"
    if settings.file is not None:
        live = read_live(settings.file)
        provider, where = live.get("provider", ""), f"{settings.file.name}: `live.provider`"
        if live.keys() - {"provider"}:
            raise BadSettings(f"{settings.file.name}: `live` of a speech model has only `provider`")
    make = PROVIDERS.get(provider) if isinstance(provider, str) else None
    if make is None:
        raise BadSettings(f"{where} can only be one of: {', '.join(sorted(PROVIDERS))}")
    quick = make(settings)
    if settings.second is None:
        return quick
    from .second import with_second

    return with_second(quick, settings, settings.second)


__all__ = ["PROVIDERS", "Recogniser", "RecogniserError", "Spoken", "recogniser_from"]
