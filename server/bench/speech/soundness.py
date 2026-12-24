"""Finds sound files that cannot be right. It measures sound and understands no words.

It notices a voice that says nothing, far too little or far too much, that is clipped or only noise, or that
has long gaps. It notices most voices that lose half of their words, and few that lose less. **It cannot
notice a voice that says the wrong word clearly.** Only somebody who listens can.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from . import sound
from .sentences import SENTENCES
from .voices import LEAD_MS, VOICE_LEVEL, Clip

#: About how long a part takes: something for the slower end, and more for each letter or vowel sign.
END_MS, LETTER_MS = 120.0, 75.0
PACE = (0.45, 1.9)  #: How much faster or slower than that is still speech.
LEVEL_OFF = 1.6  #: The voice may be so many times louder or softer than wanted.
GAP_MS = 350.0  #: Nobody pauses longer than this inside a part, because the pauses are between the parts.
WINDOW_MS = 20.0
QUIET = 0.06  #: Less than this share of the level of the part is a gap.

CUT = 0.7  #: A voice fades out. One that ends in the middle is still this loud in its last window.
STEADY = 0.65  #: Speech goes up and down. In noise, the softer windows are nearly as loud as the louder ones.
TOPS = 0.03  #: Of the samples, how many may be nearly as loud as the loudest. More of them means clipping.


@dataclass(frozen=True)
class Part:
    """What was measured in one spoken part."""

    clip: str
    lang: str
    text: str
    ms: float
    pace: float  #: The length, compared with how long it should take.
    level: float
    peak: float
    longest_gap_ms: float
    last_window: float  #: How loud the end is, compared with the whole part.
    steady: float  #: How loud the softer windows are, compared with the louder ones.
    tops: float  #: The share of samples that are nearly as loud as the loudest.
    noisy: bool  #: Whether there is noise behind the voice on purpose. Then the end cannot be judged.

    @property
    def problems(self) -> tuple[str, ...]:
        """What cannot be right."""
        low, high = PACE
        found = {
            "too short for its words": self.pace < low,
            "too long for its words": self.pace > high,
            "too soft": self.level < VOICE_LEVEL / LEVEL_OFF,
            "too loud": self.level > VOICE_LEVEL * LEVEL_OFF,
            "clipped": self.peak >= 0.999 or self.tops > TOPS,
            "only noise": self.steady > STEADY,
            "a long gap inside": self.longest_gap_ms > GAP_MS,
            "cut off at the end": self.last_window > CUT and not self.noisy,
        }
        return tuple(name for name, wrong in found.items() if wrong)


def parts(clip: Clip, folder: Path) -> list[Part]:
    """Measures every spoken part of a clip."""
    heard, rate = sound.read(folder / clip.file)
    if rate != sound.RATE:
        raise ValueError(f"{clip.file} has the wrong rate")
    pause = {s.name: s.pause_ms for s in SENTENCES}.get(clip.name, 0)
    found, start = [], float(LEAD_MS)
    for text, end in zip(clip.parts, clip.ends_ms, strict=True):
        found.append(_part(clip, text, heard[sound.samples(start) : sound.samples(end)]))
        start = end + pause
    return found


def _part(clip: Clip, text: str, said: Sequence[int]) -> Part:
    level = sound.loudness(said)
    size = sound.samples(WINDOW_MS)
    windows = [sound.loudness(said[n : n + size]) for n in range(0, max(len(said) - size + 1, 1), size)]
    longest = run = 0
    for one in windows:
        run = run + 1 if one < level * QUIET else 0
        longest = max(longest, run)
    ms = sound.milliseconds(len(said))
    letters = sum(unicodedata.category(c)[0] in "LM" for c in text)
    usual = END_MS + LETTER_MS * letters
    ranked, highest = sorted(windows), max(map(abs, said), default=0)
    louder = ranked[len(ranked) * 3 // 4]
    return Part(
        clip=clip.name, lang=clip.lang, text=text, ms=round(ms), pace=round(ms / usual, 2),
        level=round(level / sound.LOUD, 4), peak=round(max(map(abs, said), default=0) / sound.LOUD, 3),
        longest_gap_ms=longest * WINDOW_MS, last_window=round(windows[-1] / level, 2) if level else 0.0,
        steady=round(ranked[len(ranked) // 4] / louder, 2) if louder else 1.0,
        tops=round(sum(abs(s) > 0.9 * highest for s in said) / max(len(said), 1), 4),
        noisy=clip.name.endswith(("_hiss", "_typing")),
    )  # fmt: skip


def problems(clips: Sequence[Clip], folder: Path) -> list[str]:
    """Everything that cannot be right, in words. Nothing means that the files may be used."""
    found = []
    for clip in clips:
        if clip.text:
            found += [f"{clip.name}, '{p.text}': {why}" for p in parts(clip, folder) for why in p.problems]
        else:
            heard, _ = sound.read(folder / clip.file)
            level = sound.loudness(heard)
            if (level == 0) != (clip.name == "silence"):
                found.append(f"{clip.name}: {'is not silent' if level else 'is silent'}")
    return found
