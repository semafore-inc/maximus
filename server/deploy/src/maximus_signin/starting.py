"""Starts the server when somebody wants it, and says how long that takes.

Without a copy that always waits, the first person of the day would only get a refusal, and with it no reason and no
time. So the service looks for a free place before it gives a grant. If there is none, it waits in line in place of the
person, which makes the platform start a copy, and tells the app to ask again. Nobody pays for that with a grant.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable

from .errors import No, Unreachable
from .platforms import Platform, Room, State
from .store import Store

log = logging.getLogger("maximus.signin")

#: How soon the app should ask again, in seconds.
ASK_AGAIN = {State.STARTING: 10, State.FULL: 15, State.BLOCKED: 60, State.BROKEN: 60}
_CODES = {
    State.STARTING: "starting",
    State.FULL: "full",
    State.BLOCKED: "cannot_start",
    State.BROKEN: "cannot_start",
}
#: The start goes on for this long after somebody has last asked for it. An app may ask only once a minute.
WANTED = 90.0
#: What is known about the places is not asked for again within this time, unless there was one.
FRESH = 2.0
#: How long to leave a platform alone that did not answer, and at least between two waits in line.
AGAIN = 2.0


class Starts:
    """Whether there is a place, and what to say if there is none."""

    def __init__(
        self, platform: Platform, store: Store, clock: Callable[[], float], *, usual: float, most: float
    ) -> None:
        self._platform = platform
        self._store = store
        self._clock = clock
        self._usual = usual  # how long a start takes, until one was measured
        self._most = most  # how many starts one person may cause in a day
        self._room = Room(State.FREE)
        self._looked = -math.inf
        self._looks = 0
        self._looking = asyncio.Lock()
        self._asked = -math.inf  # when somebody last wanted a place that was not there
        self._began = 0.0
        self._waiting: asyncio.Task[None] | None = None

    async def need_a_place(self, person: str) -> None:
        """Returns if there is one. Otherwise has the server started, and raises what the app is told."""
        await self._look()
        now, state = self._clock(), self._room.state
        if state is State.FREE:
            return
        if state in (State.STARTING, State.BLOCKED):
            self._start(person, now)
        ready = self._ready_in(now) if state is State.STARTING else None
        raise No(503, _CODES[state], {"ask_again_s": ASK_AGAIN[state], "ready_in_s": ready})

    async def _look(self) -> None:
        """Asks the platform. All who come while it answers share that answer."""
        before = self._looks
        async with self._looking:
            is_known = self._room.state is not State.FREE and self._clock() - self._looked < FRESH
            if self._looks != before or is_known:
                return
            self._room = await self._platform.room()
            self._looked = self._clock()
            self._looks += 1

    def _ready_in(self, now: float) -> int | None:
        """A rough time in whole tens of seconds. ``None`` once it takes longer than usual."""
        left = (self._store.usual_start() or self._usual) - (now - self._since())
        return math.ceil(left / 10) * 10 if left > 0 else None

    def _since(self) -> float:
        return self._began if self._room.since is None else min(self._room.since, self._clock())

    def _start(self, person: str, now: float) -> None:
        """Waits in line, if nobody does. A start costs money, so each person can cause only so many in a day."""
        if self._waiting is None or self._waiting.done():
            if self._room.state is State.STARTING and self._room.since is None:  # no copy comes yet
                if self._store.starts(person, now) >= self._most:
                    raise No(429, "daily_limit")
                self._store.add_start(person, now)
            self._waiting = asyncio.create_task(self._wait_in_line())
        if now - self._asked > WANTED:
            self._began = now
        self._asked = now

    async def _wait_in_line(self) -> None:
        """Until there is a place, or nobody wants one any more."""
        while self._clock() - self._asked <= WANTED:
            try:
                if await self._platform.wait_for_a_place():
                    took = self._clock() - self._since()
                    log.info("the server is ready after about %.0f s", took)
                    if self._room.since is not None:  # else it may have begun long before somebody asked
                        self._store.note_start(took)
                    self._looked = -math.inf
                    return
            except Unreachable as error:
                log.warning("could not wait for a place: %s", error)
            except Exception as error:
                log.error("could not wait for a place: %s", type(error).__name__)
            await asyncio.sleep(AGAIN)
        log.info("nobody waits for the server any more")

    async def close(self) -> None:
        """Leaves the line."""
        if self._waiting is not None:
            self._waiting.cancel()
            await asyncio.gather(self._waiting, return_exceptions=True)
