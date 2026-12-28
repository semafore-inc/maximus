"""Hears speech twice: at once with a quick recogniser, and as a whole with a more exact one when it ends.

The words show while the person speaks, as before. The text of the second one comes last, so that is the one
that counts, unless ``careful.py`` knows better, or it fails, or takes too long.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator, Sequence
from contextlib import aclosing
from typing import Protocol

from ..settings import MOST_WORDS, SecondHearing
from . import Recogniser, RecogniserError, Spoken
from .careful import choose
from .times import with_times

log = logging.getLogger("maximus.recogniser")

#: How much later than the first text the second one may come.
PATIENCE_S = SecondHearing.patience
#: Of sound that is kept for the second one. Nobody would wait for longer speech to be heard again.
LONGEST_S = 60


class Exact(Protocol):
    """Hears a whole utterance: see :class:`~maximus_server.recognisers.again.Again`."""

    name: str

    async def hear(self, sound: bytes, expected: Sequence[str] = ()) -> str:
        """The text of mono 16-bit PCM."""
        ...

    def was_late(self) -> None:
        """Nobody waited for the last answer any longer."""
        ...

    async def ready(self) -> None:
        """Waits until it can hear."""
        ...

    def close(self) -> None:
        """Ends what it has started."""
        ...


class HearsTwice:
    """See :class:`~maximus_server.recognisers.Recogniser`. ``expected``: words that people often say."""

    def __init__(
        self, quick: Recogniser, exact: Exact, *, patience: float = PATIENCE_S, expected: Sequence[str] = ()
    ) -> None:
        self._quick, self._exact = quick, exact
        self._patience, self._expected = patience, tuple(expected)
        self.name = f"{quick.name}, then {exact.name}"
        self.sample_rate = quick.sample_rate

    async def hear(
        self, sound: AsyncIterable[bytes], expected: Sequence[str] = ()
    ) -> AsyncGenerator[str | Spoken, None]:
        """``expected``: words that are likely in this utterance, before those that always are."""
        words = tuple(dict.fromkeys((*expected, *self._expected)))[:MOST_WORDS]
        second = _Second(self._exact, words, LONGEST_S * 2 * self.sample_rate)
        last: str | Spoken = ""
        try:
            async with aclosing(self._quick.hear(second.listen(sound))) as texts:
                async for last in texts:
                    yield last
            first = last.text if isinstance(last, Spoken) else last
            if not first.strip():
                return  # a model that must write something invents it
            text = await self._better(first, second, words)
            if text != first:
                yield with_times(text, last) if isinstance(last, Spoken) else text
        finally:
            await second.end()

    async def ready(self) -> None:
        """Waits until the second one can hear. The first one shows words without that."""
        await self._exact.ready()

    def close(self) -> None:
        """Ends the program of the second one, if it has its own."""
        self._exact.close()

    async def _better(self, first: str, second: _Second, words: Sequence[str]) -> str:
        began = time.monotonic()
        heard, why = await second.text(self._patience)
        if heard is None:
            text = first
        else:
            text, why = choose(first, heard, words)
        waited = 1000 * (time.monotonic() - began)
        if why is None:
            log.info("the speech was heard twice, which took %.0f ms more", waited)
        else:
            log.info("the first text of the speech was kept, after %.0f ms more: %s", waited, why)
        return text


class _Second:
    """The second hearing of one utterance. It begins with the end of the sound."""

    def __init__(self, exact: Exact, words: Sequence[str], most: int) -> None:
        self._exact, self._words, self._most = exact, words, most
        self._task: asyncio.Task[str] | None = None

    async def listen(self, sound: AsyncIterable[bytes]) -> AsyncIterator[bytes]:
        """Passes the sound on, and keeps it."""
        kept = bytearray()
        async for piece in sound:
            if len(kept) <= self._most:
                kept += piece
            yield piece
        if kept and len(kept) <= self._most:
            self._task = asyncio.create_task(self._exact.hear(bytes(kept), self._words))

    async def text(self, patience: float) -> tuple[str | None, str | None]:
        """What it heard, or why there is nothing."""
        if self._task is None:
            return None, "the speech was too long to be heard twice"
        await asyncio.wait({self._task}, timeout=patience)
        if not self._task.done():
            self._exact.was_late()
            return None, f"it took longer than {1000 * patience:.0f} ms"
        try:
            return self._task.result(), None
        except RecogniserError as error:
            return None, str(error)
        except Exception as error:  # the first text is there, whatever went wrong here
            return None, f"it failed with {type(error).__name__}"

    async def end(self) -> None:
        """Nobody wants it any more."""
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
