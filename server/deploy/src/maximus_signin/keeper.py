"""Watches the open sessions, so that nobody stays who may not, and nobody takes more than their share."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .errors import No, Unreachable
from .platforms import Grant, Platform
from .store import Device, Session, Store

log = logging.getLogger("maximus.signin")

#: How long a grant can open a session.
GRANT_SECONDS = 60


@dataclass(frozen=True)
class Limits:
    """What one person may do."""

    sessions: int = 1  #: At once. A new one ends the oldest, because a lost connection can linger.
    devices: int = 5
    days: float = 30  #: After this long a device has to sign in again.
    minutes_a_day: float = 240
    grants_a_minute: int = 12
    seconds: int = 3600  #: The longest session. The app then connects again by itself.
    claim: float = 30  #: How long a session may be open before somebody has said that it is theirs.
    look: float = 10  #: How often the open sessions are compared with what we know.
    unclaimed: int = 3  #: Grants of one person that may be on their way at once.
    blind: float = 60  #: Without a look at the open sessions for this long, nobody gets a grant.

    @property
    def least(self) -> float:
        """What each grant costs of the day, in seconds, because a session can last this long before we know whose it
        is. The time of a claimed session counts only after it. Without this, very short sessions would be free."""
        return self.claim + self.look


class Keeper:
    """Gives grants, and ends sessions."""

    def __init__(
        self, store: Store, platform: Platform, limits: Limits, clock: Callable[[], float] = time.time
    ) -> None:
        self._store = store
        self._platform = platform
        self._limits = limits
        self._clock = clock
        self._strange: dict[str, float] = {}  # sessions that nobody has claimed, and since when
        self._looked: float | None = None
        self._looking = asyncio.Lock()

    async def grant(self, device: Device) -> Grant:
        """Lets a device open one session."""
        limits = self._limits
        if self._looked is None or self._clock() - self._looked > limits.blind:
            await self.look()  # raises if the sessions cannot be seen, because then no limit would hold
        now = self._clock()
        if self._store.used(device.person, now) >= limits.minutes_a_day * 60:
            raise No(429, "daily_limit")
        if self._store.grants(device.person, now - 60) >= limits.grants_a_minute:
            raise No(429, "too_fast")
        if self._store.unclaimed(device.person, now - GRANT_SECONDS - limits.least) >= limits.unclaimed:
            raise No(429, "too_fast")
        number = self._store.give_grant(device, now)
        try:
            grant = await self._platform.grant(limits.seconds)
        except Unreachable:
            self._store.no_grant(number)
            raise
        self._store.add_use(device.person, limits.least, now)
        if grant.session is not None:
            self._store.begin(grant.session, device, now)
        return grant

    async def claim(self, device: Device, session: str) -> None:
        """A device says which session it has opened."""
        if not self._store.begin(session, device, self._clock()):
            raise No(404, "no_such_session")
        self._strange.pop(session, None)
        mine = [s for s in self._store.sessions(self._clock()).values() if s.person == device.person]
        await self.end(s.id for s in mine[: max(0, len(mine) - self._limits.sessions)])

    async def end(self, names: Iterable[str]) -> None:
        """Ends sessions now. What fails is tried again at the next look."""
        for name in tuple(names):
            try:
                await self._platform.end(name)
            except Unreachable as error:
                log.warning("a session was not ended yet: %s", error)

    async def look(self) -> None:
        """Compares what is open with what may be open."""
        async with self._looking:
            await self._look()

    async def _look(self) -> None:
        asked = self._clock()
        live = await self._platform.live()
        now = self._clock()
        known = self._store.sessions(now)
        self._count(known, live, now)
        self._strange = {name: self._strange.get(name, now) for name in live - known.keys()}
        await self.end(self._unwelcome(known, live, now))
        # A session that was claimed a moment ago may not be in the list yet.
        settled = asked - self._limits.claim - 60
        self._store.ended({s.id for s in known.values() if s.id not in live and s.begun < settled})
        self._store.tidy(now)

    def _count(self, known: dict[str, Session], live: set[str], now: float) -> None:
        # After a pause of this service, only a little is counted, in favour of the person.
        passed = min(now - self._looked, 6 * self._limits.look) if self._looked is not None else 0.0
        self._looked = now
        for name in live & known.keys():
            beyond = now - known[name].begun - self._limits.least  # what came before is paid already
            self._store.add_use(known[name].person, max(0.0, min(passed, beyond)), now)

    def _unwelcome(self, known: dict[str, Session], live: set[str], now: float) -> list[str]:
        unclaimed = [name for name, since in self._strange.items() if now - since >= self._limits.claim]
        people: dict[str, list[Session]] = {}
        for session in known.values():  # the oldest first
            if session.id in live:
                people.setdefault(session.person, []).append(session)
        too_many = [s.id for own in people.values() for s in own[: max(0, len(own) - self._limits.sessions)]]
        over = {p for p in people if self._store.used(p, now) >= self._limits.minutes_a_day * 60}
        out = [s.id for own in people.values() for s in own if not s.welcome or s.person in over]
        found = list(dict.fromkeys((*unclaimed, *out, *too_many)))
        if found:
            log.info("ending %d sessions: %d of nobody, %d not allowed any more", len(found), len(unclaimed), len(out))
        return found

    async def run(self) -> None:
        """Looks again and again. Never returns."""
        while True:
            try:
                await self.look()
            except Unreachable as error:
                log.warning("could not look at the sessions: %s", error)
            except Exception as error:
                log.error("could not look at the sessions: %s", type(error).__name__)
            await asyncio.sleep(self._limits.look)
