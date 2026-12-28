"""Plays recordings to a recogniser through the server's own code, as fast as they were spoken."""

from __future__ import annotations

import asyncio
import logging
import time
from array import array
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

from maximus_server.recognisers import Recogniser, RecogniserError, Spoken

from ..speech import sound
from .folder import Clip

PIECE_MS = 100
#: The server hears this much quiet before it knows that somebody has stopped speaking.
TAIL_MS = 500
LONGEST_WAIT_S = 60.0
_KEPT = "the first text of the speech was kept"


@dataclass(frozen=True)
class Heard:
    """What became of one recording."""

    text: str
    after_ms: float | None = None  #: From the end of the sound to the last text.
    fault: str | None = None
    first_kept: bool = False  #: The second text was not used.


class _Notes(logging.Handler):
    """Listens to the log for what became of the second text. No word that was said is in it."""

    def __init__(self) -> None:
        super().__init__()
        self.kept = False

    def emit(self, record: logging.LogRecord) -> None:
        self.kept = self.kept or _KEPT in record.getMessage()


async def play(recogniser: Recogniser, clips: Sequence[Clip], *, fast: bool) -> list[Heard]:
    """Each one alone. The first one is heard twice, because the first of all takes longer."""
    if clips:
        await _hear(recogniser, clips[0], fast=True)
    return [await _hear(recogniser, clip, fast=fast) for clip in clips]


async def _hear(recogniser: Recogniser, clip: Clip, *, fast: bool) -> Heard:
    said = sound.resampled(*sound.read(clip.path))
    whole = sound.joined([said, sound.silence(TAIL_MS)])
    ended = time.monotonic()

    async def pieces() -> AsyncIterator[bytes]:
        nonlocal ended
        began = time.monotonic()
        for number, piece in enumerate(_cut(whole), 1):
            if not fast:  # a piece can only be sent once it was spoken
                await asyncio.sleep(max(0.0, began + number * PIECE_MS / 1000 - time.monotonic()))
            yield piece
        ended = time.monotonic()

    log, notes = logging.getLogger("maximus.recogniser"), _Notes()
    log.addHandler(notes)
    text = ""
    try:
        async with asyncio.timeout(LONGEST_WAIT_S + len(whole) / sound.RATE):
            async for one in recogniser.hear(pieces()):
                text = one.text if isinstance(one, Spoken) else one
    except (RecogniserError, TimeoutError) as error:
        return Heard("", fault=str(error) or "no answer")
    finally:
        log.removeHandler(notes)
    after = None if fast else 1000 * (time.monotonic() - ended)
    return Heard(text, after, first_kept=notes.kept)


def _cut(whole: array[int]) -> list[bytes]:
    size = sound.samples(PIECE_MS)
    return [sound.as_bytes(whole[at : at + size]) for at in range(0, len(whole), size)]
