"""Puts a second, more exact recogniser behind the first one, as the operator set it."""

from __future__ import annotations

from ..settings import BadSettings, SecondHearing, SpeechSettings
from . import Recogniser
from .again import LLAMA, NEMO, Again
from .beside import Beside
from .nemo import NemoRecogniser
from .twice import HearsTwice


def with_second(quick: Recogniser, settings: SpeechSettings, second: SecondHearing) -> Recogniser:
    """Both together. A program of the second one starts here, but not before that of the first one."""
    if second.program is None:
        if not isinstance(quick, NemoRecogniser):
            raise BadSettings("MAXIMUS_SPEECH_SECOND can only be same with MAXIMUS_SPEECH_PROVIDER nemo")
        exact = Again(
            settings.model or "unnamed",
            settings.url,
            NEMO,
            key=settings.key,
            beside=settings.beside,
            may_restart=False,
        )
    elif settings.program is not None and settings.beside is None:
        return quick  # somebody only looks for mistakes in the settings
    else:
        how = LLAMA if second.kind == "llama" else NEMO
        exact = Again(second.program.stem, "", how, beside=Beside(second.program))
    return HearsTwice(quick, exact, patience=second.patience, expected=second.words)
