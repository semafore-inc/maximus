"""Puts pictures together of which the device sends only the areas that changed.

That takes a moment, so it happens beside everything else, and Stop never waits for it. What counts is when a
picture arrived, not when it was ready: otherwise one from before a step could pass for its result.
"""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Any

from .seeing import Area, Frame
from .session import LiveSession
from .thin.session import ThinSession

log = logging.getLogger("maximus.pictures")

#: One that takes longer is given up, so that the next one gets its turn.
MOST_SECONDS = 5.0


@dataclass(frozen=True)
class _Arrived:
    """A picture in parts, whose it is, and which arrival it was."""

    picture: Any  # a ``semafore.Picture``, which the released semafore does not have
    live: LiveSession | ThinSession
    arrival: int


class Assembler:
    """Puts the pictures of one connection together, one at a time. Only the newest one waits."""

    def __init__(self) -> None:
        self._waiting: _Arrived | None = None
        self._task: asyncio.Task[None] | None = None
        self._closed = False

    def take(self, picture: Any, live: LiveSession | ThinSession) -> None:
        """Takes a picture that has just arrived, and returns at once."""
        if self._closed:
            return
        self._waiting = _Arrived(picture, live, live.frames.arrive())
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._work())

    def close(self) -> None:
        """The connection is gone. What is not ready by now was never seen."""
        self._waiting, self._closed = None, True
        if self._task is not None:
            self._task.cancel()

    async def _work(self) -> None:
        while (found := self._waiting) is not None:
            self._waiting = None
            try:
                async with asyncio.timeout(MOST_SECONDS):
                    image = await found.picture.image()
                areas, since = _what_changed(found.picture, found.live)
                frame = Frame(image.seq, image.captured_at_ms, 1, image.media_type, image.data, areas, since)
                found.live.picture(frame, arrival=found.arrival)
            except Exception as error:
                # semafore has asked the device for a full picture. Until then, nothing new was seen.
                # The type only: the message could hold anything.
                log.warning("a picture could not be put together: %s", type(error).__name__)


def _what_changed(picture: Any, live: LiveSession | ThinSession) -> tuple[tuple[Area, ...] | None, int]:
    """The areas that changed since the oldest picture that the session still has, and its number."""
    since = live.frames.oldest
    if since is None or not since < picture.seq:
        return None, 0
    try:
        wide, high = 1000 / picture.width, 1000 / picture.height
        areas = tuple(
            Area(
                math.floor(a.x * wide),
                math.floor(a.y * high),
                math.ceil(a.width * wide),
                math.ceil(a.height * high),
                a.seq,
                getattr(a, "data", b""),
            )
            for a in picture.changed_since(since)
        )
    except (AttributeError, ZeroDivisionError):  # another semafore. Then any difference counts as a change
        return None, 0
    return areas, since
