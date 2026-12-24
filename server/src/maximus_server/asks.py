"""Which of the person's numbered requests a message belongs to. See "When a request is open" in the contract.

The device gives a number to everything that opens a request. Every task and action names the newest number it
belongs to, also while the person is still speaking. ``done``, ``failed`` and ``ignored`` close a request, so
they may only name a number that was heard to its end.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

#: Words can overtake the message that numbers them, because they travel on another track.
OVERTAKEN_S = 1.0
#: How long the first step waits for such a number. The device refuses a step without one.
NUMBER_S = 0.15


@dataclass(frozen=True)
class _Unnumbered:
    """Words whose number has not come yet."""

    utterance: str
    since: float
    ours: bool
    finished: bool = False


class Asks:
    """Matches numbers to utterances. Times are in seconds."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self.current: int | None = None  #: The newest number that the work belongs to.
        self.heard: int | None = None  #: The newest number that was heard to its end.
        self._told: int | None = None
        self._silent: dict[int, float] = {}  # no words yet: when it was opened
        self._spoken: dict[str, int] = {}  # by utterance, while its words arrive
        self._unnumbered: _Unnumbered | None = None

    @property
    def due(self) -> bool:
        """Whether something was heard to its end that the device has not been answered."""
        return self.heard is not None and self.heard != self._told

    def opened(self, number: int, now: float) -> None:
        """New speech started. Its words come later, or have just begun to."""
        early, self._unnumbered = self._unnumbered, None
        if early is None or now - early.since > OVERTAKEN_S:
            self._silent = {**self._silent, number: now}
        elif early.finished:
            self.complete(number)
        else:
            self._spoken = {**self._spoken, early.utterance: number}
            if early.ours:
                self._work_on(number)

    def words(self, utterance: str, now: float, *, ours: bool = True) -> None:
        """Words of an utterance. The first ones belong to the oldest number that has none."""
        number = self._spoken.get(utterance)
        if number is None and self._silent:
            number = min(self._silent)
            self._silent = {n: at for n, at in self._silent.items() if n != number}
            self._spoken = {**self._spoken, utterance: number}
        if number is not None:
            if ours:
                self._work_on(number)
            return
        early = self._unnumbered
        if early is None or early.utterance != utterance:
            early = _Unnumbered(utterance, now, ours)
        self._unnumbered = replace(early, ours=ours)

    def finished(self, utterance: str) -> None:
        """An utterance is complete."""
        number = self._spoken.get(utterance)
        self._spoken = {u: n for u, n in self._spoken.items() if u != utterance}
        if number is not None:
            self.complete(number)
        elif self._unnumbered is not None and self._unnumbered.utterance == utterance:
            self._unnumbered = replace(self._unnumbered, finished=True)

    def complete(self, number: int) -> None:
        """Everything up to this number was heard: it was typed, or needs no words."""
        self.heard = max(number, self.heard or 0)
        self._work_on(number)
        self._silent = {n: at for n, at in self._silent.items() if n > number}

    def _work_on(self, number: int) -> None:
        self.current = max(number, self.current or 0)

    def wait_for_number(self, now: float) -> float:
        """How many seconds a step should still wait for the number of the newest words."""
        early = self._unnumbered
        return max(0.0, early.since + NUMBER_S - now) if early is not None and early.ours else 0.0

    def expire(self, before: float) -> None:
        """Speech that was opened before this moment and never had words was a noise."""
        noises = [n for n, at in self._silent.items() if at <= before]
        if noises:
            self.complete(max(noises))

    def oldest_silent(self) -> float | None:
        """When the first number that still has no words was opened."""
        return min(self._silent.values(), default=None)

    def told(self) -> None:
        """The device was answered about ``heard``."""
        self._told = self.heard

    def close(self) -> None:
        """The person pressed Stop. The device expects no answer to anything from before."""
        self._reset()
