"""Where in the sound of one utterance somebody begins to speak.

The Mac app does the same for speech that it recognises itself, see ``Loudness.swift``.
"""

from __future__ import annotations

from array import array
from bisect import bisect_right
from collections.abc import AsyncIterable, AsyncIterator
from operator import mul

from .wire import SAMPLE_RATE

BLOCK = 320  #: 20 ms.
BLOCK_S = BLOCK / SAMPLE_RATE
GAP = 8  #: 160 ms, in blocks. Shorter quiet is the middle of a word, as before a "t".
SOFTEST = 131.0  #: Softer than this is quiet in any room: 0.004 of the loudest.
ROOM = 98.0  #: How loud a room is taken to be before anything is known of it: 0.003 of the loudest.
ABOVE = 3.0  #: Speech is so many times as loud as the room.
RISES = 0.002  #: How fast a room that gets louder is believed, per block.


class Loudness:
    """Listens to the sound on its way to the recogniser. All places are in seconds from its start."""

    def __init__(self) -> None:
        self._loud: list[bool] = []
        self._onsets: list[int] = []  # blocks at which somebody began to speak after a gap
        self._rest = b""
        self._room = ROOM

    async def listen(self, sound: AsyncIterable[bytes]) -> AsyncIterator[bytes]:
        """The same sound."""
        async for piece in sound:
            self.hear(piece)
            yield piece

    def hear(self, piece: bytes) -> None:
        """Takes in 16-bit sound, in pieces of any length."""
        sound, size = self._rest + piece, 2 * BLOCK
        whole = len(sound) - len(sound) % size
        for start in range(0, whole, size):
            self._add(array("h", sound[start : start + size]))
        self._rest = sound[whole:]

    def _add(self, block: array[int]) -> None:
        level = (sum(map(mul, block, block)) / BLOCK) ** 0.5
        self._loud.append(level > max(SOFTEST, self._room * ABOVE))
        self._room = level if level < self._room else self._room + (level - self._room) * RISES
        at = len(self._loud) - 2  # a click fills no two blocks
        if at >= 0 and all(self._loud[at:]) and not any(self._loud[max(0, at - GAP) : at]):
            self._onsets.append(at)

    def is_loud(self, at: float) -> bool:
        """Whether somebody speaks at this place."""
        block = _block(at)
        return block < len(self._loud) and self._loud[block]

    def onset(self, after: float, up_to: float) -> float | None:
        """The last place from ``after`` up to ``up_to`` at which somebody began to speak after a gap."""
        found = bisect_right(self._onsets, _block(up_to)) - 1
        if up_to < 0 or found < 0 or self._onsets[found] < _block(after):
            return None
        return self._onsets[found] * BLOCK_S


def _block(at: float) -> int:
    return int(max(0.0, at) / BLOCK_S + 1e-6)
