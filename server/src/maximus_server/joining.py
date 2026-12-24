"""Makes one sentence of speech that reaches us in pieces.

A microphone can go quiet in the middle of a sentence: a lost connection, a muted track. What follows must
never be taken for a sentence of its own, because "do not", a gap, "delete the files" is one request.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from .messages import WordUpdate

#: ``live``: more may come. ``final``: this part is complete. ``gap``: the audio stopped, and everything up to
#: there is known. ``lost``: some of what was said is not known. ``over``: no more words. The recogniser is
#: sure that it heard the whole speech this part belongs to, also across gaps.
PartState = Literal["live", "final", "gap", "lost", "over"]


@dataclass(frozen=True)
class Part:
    """One part of what is being said, as heard so far. Numbers rise within a ``source``."""

    source: str
    number: int
    text: str
    state: PartState


@dataclass(frozen=True)
class _Speech:
    name: str
    source: str
    number: int
    before: str = ""  # what earlier parts said
    text: str = ""
    cut: bool = False  # the newest part ended, but the speech did not
    lost: bool = False


@dataclass(frozen=True)
class Joined:
    """The whole speech so far. ``goes_on`` is true for the first words after a cut."""

    update: WordUpdate
    goes_on: bool = False


class OneSpeech:
    """Joins parts until the speech is known to be over."""

    def __init__(self) -> None:
        self._count = 0
        self._open: _Speech | None = None
        self._closed: tuple[tuple[str, int], ...] = ()  # the last parts that are over

    @property
    def cut(self) -> bool:
        """Whether speech was cut off and has neither gone on nor ended."""
        return self._open is not None and self._open.cut

    @property
    def lost(self) -> bool:
        """Whether some of it is not known."""
        return self._open is not None and self._open.lost

    def holds(self, name: str | None) -> bool:
        """Whether this utterance is the speech that is still open."""
        return self._open is not None and self._open.name == name

    def take(self, part: Part) -> Joined | None:
        """The whole speech with this part, or ``None`` if the part changes nothing."""
        if (part.source, part.number) in self._closed:
            return None
        if part.state == "over":
            return self._over(part)
        speech, goes_on = self._place(part)
        text = _join(speech.before, part.text)
        lost = speech.lost or part.state == "lost"
        final = part.state == "final" and not lost
        self._open = replace(speech, text=text, lost=lost, cut=part.state != "live")
        if final:
            self.close()
        return Joined(WordUpdate(speech.name, text, final), goes_on)

    def _place(self, part: Part) -> tuple[_Speech, bool]:
        """The speech this part belongs to, and whether it goes on after a cut."""
        speech = self._open
        if speech is None:
            self._count += 1
            return _Speech(f"speech-{self._count}", part.source, part.number), False
        if (speech.source, speech.number) == (part.source, part.number):
            return speech, False
        return replace(speech, source=part.source, number=part.number, before=speech.text), True

    def _over(self, part: Part) -> Joined | None:
        speech = self._open
        # A late word about earlier speech says nothing about what is being said now.
        if speech is None or not speech.cut or speech.source != part.source or part.number < speech.number:
            return None
        self._open = replace(speech, number=part.number)
        self.close()
        return Joined(WordUpdate(speech.name, speech.text, True))

    def interrupt(self) -> None:
        """The connection was lost, or nothing came for a long time. The next words still belong to this."""
        if self._open is not None:
            self._open = replace(self._open, cut=True)

    def close(self) -> None:
        """Nothing more belongs to this speech."""
        if self._open is not None:
            self._closed = (*self._closed, (self._open.source, self._open.number))[-20:]
        self._open = None


def _join(before: str, after: str) -> str:
    return " ".join(f"{before} {after}".split())
