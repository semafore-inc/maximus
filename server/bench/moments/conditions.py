"""What the server cannot change: speech, programs, the connection and the model, and how long each takes.

Some of these times were measured, and the others are assumptions. The comments say which is which. So the
results compare two servers, or two conditions, with each other. They are no promise for a real computer.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

_Z95 = 1.645  #: So many deviations above the middle lies the slowest twentieth.


@dataclass(frozen=True)
class Spread:
    """Times in seconds that are mostly near ``p50`` and sometimes much longer (log-normal)."""

    p50: float
    p95: float

    def draw(self, rng: random.Random) -> float:
        """One of them."""
        if self.p50 <= 0:
            return 0.0
        return self.p50 * math.exp(rng.gauss(0, 1) * math.log(self.p95 / self.p50) / _Z95)


@dataclass
class Draws:
    """Chance, but the same in every run. Each kind of thing has its own, so they do not move each other."""

    seed: str
    _kinds: dict[str, random.Random] = field(default_factory=dict)

    def of(self, kind: str) -> random.Random:
        """The chance for one kind of thing."""
        return self._kinds.setdefault(kind, random.Random(f"{self.seed}/{kind}"))

    def time(self, kind: str, spread: Spread) -> float:
        """The next time of this kind."""
        return spread.draw(self.of(kind))


@dataclass(frozen=True)
class Conditions:
    """Times are in seconds."""

    #: From the end of a word to its text. Measured with a small recogniser on a laptop.
    shown: Spread = Spread(0.186, 0.652)
    #: From the end of the silence to the final text. Measured with the same one.
    final: Spread = Spread(0.132, 0.306)
    silence: float = 0.5  #: The Mac app takes a sentence for finished after this long.
    #: Whether the recogniser writes a full stop after the last word of a sentence, with that word. The app
    #: then takes the sentence for finished sooner. Nemotron is asked for punctuation. Whether it writes the
    #: full stop that early was not measured, so it is off unless asked for.
    full_stops: bool = False
    misheard: float = 0.0  #: How often a word is first shown as another one. Assumed.
    #: Until a hosted model has answered. Measured over one morning.
    answer: Spread = Spread(0.93, 1.83)
    check: Spread = Spread(1.25, 2.55)  #: The same for a check, which has several pictures.
    cold: float = 0.0  #: How much longer the first answer of a session takes. Assumed.
    link: Spread = Spread(0.001, 0.003)  #: One way between the device and the server.
    travel: float = 0.09  #: The app moves its pointer for so long before a click.
    #: Reading the control before a step. Measured with the travel over the same morning.
    act: Spread = Spread(0.03, 0.4)
    #: The app holds a step for so long after it came, if the sentence may still go on. What only moves
    #: around runs at once if its part of the sentence is clear.
    hold: float = 0.4
    #: The app holds a step for older words for so long after a new voice began. 0: it does not.
    voice_hold: float = 0.0
    effect: Spread = Spread(0.15, 0.6)  #: Until a program shows what a step did. Assumed.
    settle: Spread | None = None  #: How much longer it then shows only half of it, if it does. Assumed.
    clock: float | None = None  #: How often something else moves on the screen. Assumed.
    pictures: float = 0.25  #: The app sends one picture in this time at most.


_USUAL = Conditions()
_NOISY = replace(_USUAL, shown=Spread(0.35, 1.1), final=Spread(0.25, 0.7), misheard=0.1)
_BUSY = replace(_USUAL, clock=0.4, settle=Spread(0.3, 1.2))
_SLOW = replace(_USUAL, effect=Spread(0.7, 2.0))
_AWAY = replace(_USUAL, link=Spread(0.04, 0.09))

#: Each differs from the usual one in one thing, so that its cost can be read off. The last has them all.
CONDITIONS: Mapping[str, Conditions] = {
    "usual": _USUAL,
    "noisy speech": _NOISY,
    "busy screen": _BUSY,
    "slow programs": _SLOW,
    "server far away": _AWAY,
    "cold start": replace(_USUAL, cold=1.5),
    "fast model": replace(_USUAL, answer=Spread(0.17, 0.25), check=Spread(0.25, 0.4)),
    "everything at once": replace(
        _BUSY,
        shown=_NOISY.shown, final=_NOISY.final, misheard=_NOISY.misheard,
        effect=_SLOW.effect, link=_AWAY.link, cold=1.5,
    ),
}  # fmt: skip
