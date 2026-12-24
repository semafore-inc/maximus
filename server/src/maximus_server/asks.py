"""Which of the person's numbered requests have been heard. See "When a request is open" in the contract.

The device gives a number to everything that opens a request. A task message that repeats a number says that
everything up to it was heard and is being dealt with, so a number must not be repeated too early.
"""

from __future__ import annotations

#: Words can overtake the message that numbers them, because they travel on another track.
OVERTAKEN_S = 1.0


class Asks:
    """Matches numbers to utterances. Times are in seconds."""

    def __init__(self) -> None:
        self.heard: int | None = None  #: The newest number that was heard to its end.
        self._told: int | None = None
        self._silent: dict[int, float] = {}  # no words yet: when it was opened
        self._spoken: dict[str, int] = {}  # by utterance, while its words arrive
        self._unnumbered: tuple[str, float] | None = None

    @property
    def due(self) -> bool:
        """Whether something was heard that the device has not been told about."""
        return self.heard is not None and self.heard != self._told

    def opened(self, number: int, now: float) -> None:
        """New speech started. Its words come later, or have just begun to."""
        early = self._unnumbered
        self._unnumbered = None
        if early is not None and now - early[1] <= OVERTAKEN_S:
            self._spoken = {**self._spoken, early[0]: number}
        else:
            self._silent = {**self._silent, number: now}

    def began(self, utterance: str, now: float) -> None:
        """The first words of an utterance. They belong to the oldest number that has none."""
        if utterance in self._spoken:
            return
        if not self._silent:
            self._unnumbered = (utterance, now)
            return
        first = min(self._silent)
        self._silent = {n: at for n, at in self._silent.items() if n != first}
        self._spoken = {**self._spoken, utterance: first}

    def finished(self, utterance: str) -> None:
        """An utterance is complete."""
        number = self._spoken.get(utterance)
        self._spoken = {u: n for u, n in self._spoken.items() if u != utterance}
        if number is not None:
            self.complete(number)

    def complete(self, number: int) -> None:
        """Everything up to this number was heard: it was typed, or needs no words."""
        self.heard = max(number, self.heard or 0)
        self._silent = {n: at for n, at in self._silent.items() if n > number}

    def expire(self, before: float) -> None:
        """Speech that was opened before this moment and never had words was a noise."""
        noises = [n for n, at in self._silent.items() if at <= before]
        if noises:
            self.complete(max(noises))

    def oldest_silent(self) -> float | None:
        """When the first number that still has no words was opened."""
        return min(self._silent.values(), default=None)

    def told(self) -> None:
        """The device was sent ``heard``."""
        self._told = self.heard

    def close(self) -> None:
        """The person pressed Stop. The device expects no answer to anything from before."""
        self._silent = {}
        self._spoken = {}
        self._unnumbered = None
        self._told = self.heard
