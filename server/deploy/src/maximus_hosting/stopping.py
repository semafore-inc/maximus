"""The end of a server, within the few seconds that a platform gives before it cuts everything off."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass

from .frames import GOING_AWAY
from .front import Front
from .shared import SharedModel

log = logging.getLogger("maximus.hosting")

#: How long a session needs to see that the model is gone for good and to tell the device ``failed``.
GIVING_UP = 1.8
#: How long the goodbyes and the rest of the program need.
LAST = 0.7
#: The model must have been silent for this long before nobody counts as being in the middle of something.
QUIET = 1.0


@dataclass(frozen=True)
class Grace:
    """The time from the signal to the end."""

    seconds: float

    @property
    def for_work(self) -> float:
        """How long requests may still go on."""
        return max(0.0, self.seconds - GIVING_UP - LAST)


async def stop(front: Front, model: SharedModel, grace: Grace) -> None:
    """Takes nobody new, lets work finish if it can, and closes every session.

    Whoever is told ``failed`` or loses the connection connects again. The other copy of the server, or this
    one after its start, answers ``resumed`` false, and the app then looks at the screen afresh. No step runs
    twice, because the app runs each one at most once.
    """
    front.serving = False
    log.info("stopping, with %d sessions open", front.sessions)
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(grace.for_work):
            await _nobody_at_work(front, model)
    if front.sessions and model.quiet_for() < QUIET:
        log.info("some requests are not finished, and end as failed")
        model.stop()
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(min(GIVING_UP, grace.seconds)):
                await front.empty()
    model.stop()
    front.end_all(GOING_AWAY, "server_stopping")
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(LAST):
            await front.empty()


async def _nobody_at_work(front: Front, model: SharedModel) -> None:
    while front.sessions and model.quiet_for() < QUIET:  # noqa: ASYNC110 - quiet is a time, not an event
        await asyncio.sleep(0.05)
