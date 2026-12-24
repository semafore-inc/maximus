"""Speech that began before the person pressed Stop. It belongs to what was stopped, whenever its words come.

Words belong to the numbered request during which their sound began. The first of them can come much later:
the person takes a moment to say one, and a recogniser takes a moment to write it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from types import MappingProxyType

from .asks import OVERTAKEN_S

KEEP = 50
_NONE: Mapping[str, float] = MappingProxyType({})


class Leftovers:
    """Knows each piece of speech by a name. Times are in seconds."""

    def __init__(self) -> None:
        self._open: tuple[str, ...] = ()  # speech that began since the last Stop
        self._over: tuple[str, ...] = ()  # speech of which no word counts any more
        self._early: Mapping[str, float] = _NONE  # what began since a Stop, with no number yet, and when
        self._waits = False  # for the first number after a Stop
        self._stop_at = -math.inf

    def begins(self, name: str, at: float) -> None:
        """Its sound began at that time. Nobody has to know any words yet."""
        if name in self._over or name in self._open or name in self._early:
            return
        if at < self._stop_at:
            self._drop(name)
        elif self._waits:
            self._early = MappingProxyType(dict([*self._early.items(), (name, at)][-KEEP:]))
        else:
            self._open = (*self._open, name)[-KEEP:]

    def stop(self, now: float, *, numbered: bool) -> None:
        """The person pressed Stop. A device that is ``numbered`` announces the next speech."""
        self._drop(*self._open, *self._early)
        self._open, self._early = (), _NONE
        self._waits, self._stop_at = numbered, now

    def numbered(self, now: float) -> None:
        """The device has opened a request. The words of it can overtake that, but not by much."""
        self._drop(*(name for name, at in self._early.items() if now - at > OVERTAKEN_S))
        self._open = (*self._open, *(name for name in self._early if name not in self._over))[-KEEP:]
        self._waits, self._early = False, _NONE

    def is_one(self, name: str, now: float, *, old: bool = False) -> bool:
        """Whether these words do not count. ``old`` if the device says that they are from before a Stop.

        Speech that has ended is not forgotten: a recogniser can still report another end of it.
        """
        if old:
            self._drop(name)
        self.begins(name, now)
        return self._waits or name in self._over

    def _drop(self, *names: str) -> None:
        self._over = (*self._over, *(name for name in names if name not in self._over))[-KEEP:]
