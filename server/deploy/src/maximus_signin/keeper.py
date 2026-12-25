"""Watches the open sessions, so that nobody stays who may not, and nobody takes more than their share."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from .errors import No, Unreachable
from .platforms import Grant, Platform, Seen
from .reports import AHEAD, Report
from .starting import Starts
from .store import Device, Session, Store

log = logging.getLogger("maximus.signin")

#: How long a grant can open a session.
GRANT_SECONDS = 60
#: How long the last report of a session is waited for after its end.
LAST_REPORT = 60
#: A grant whose cost was given back is remembered for this long. It can wait in line and open its session late.
LATE = 3600
#: How many grants to ask the platform about in one look.
AT_ONCE = 10


@dataclass(frozen=True)
class Limits:
    """What one person may do."""

    sessions: int = 1  #: At once. A new one ends the oldest, because a lost connection can linger.
    devices: int = 5
    days: float = 30  #: After this long a device has to sign in again.
    minutes_a_day: float = 240  #: With an open request, which is what costs the machine work.
    connected_minutes_a_day: float = 720  #: Connected at all, which takes a place.
    grants_a_minute: int = 12
    starts_a_day: float = 24  #: How often one person can have a copy of the server started.
    seconds: int = 3600  #: The longest session. The app then connects again by itself.
    claim: float = 30  #: How long a session may be open before somebody has said that it is theirs.
    look: float = 10  #: How often the open sessions are compared with what we know.
    unclaimed: int = 3  #: Grants of one person that may be on their way at once.
    blind: float = 60  #: Without a look at the open sessions for this long, nobody gets a grant.
    start: float = 720  #: How long the server takes to start, until this was measured.

    @property
    def least(self) -> float:
        """What each grant costs of both limits, in seconds, because a session can last this long before we know whose
        it is. The time of a claimed session counts only after it. Without this, very short sessions would be free.
        Once the server reports about the session, its own number takes the place of this one."""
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
        self._reports: Mapping[str, Report] = {}  # the last one about each session
        self._looked: float | None = None
        self._looking = asyncio.Lock()
        self._starts = Starts(platform, store, clock, usual=limits.start, most=limits.starts_a_day)

    async def close(self) -> None:
        """Nobody waits for a start any more."""
        await self._starts.close()

    async def grant(self, device: Device) -> Grant:
        """Lets a device open one session."""
        limits = self._limits
        if self._looked is None or self._clock() - self._looked > limits.blind:
            await self.look()  # raises if the sessions cannot be seen, because then no limit would hold
        self._may_have_one(device)
        await self._place_for(device.person)
        self._may_have_one(device)  # others may have come meanwhile. From here to the note of the grant, none can
        now = self._clock()
        number = self._store.give_grant(device, now)
        try:
            grant = await self._platform.grant(limits.seconds)
        except Unreachable:
            self._store.no_grant(number)
            raise
        self._store.add_use(device.person, now, connected=limits.least, open=limits.least)
        if grant.session is not None:
            self._store.begin(grant.session, device, now, counted=limits.least, given=True)
        return grant

    def _may_have_one(self, device: Device) -> None:
        """Raises if this device gets no grant now."""
        now, limits, person = self._clock(), self._limits, device.person
        known = self._store.device(device.id)
        if known is None or known.blocked or known.expires <= now:
            raise No(401, "sign_in_again")
        if self._is_used_up(person, now):
            raise No(429, "daily_limit")
        if self._store.grants(person, now - 60) >= limits.grants_a_minute:
            raise No(429, "too_fast")
        if self._store.unclaimed(person, now - GRANT_SECONDS - limits.least) >= limits.unclaimed:
            raise No(429, "too_fast")

    async def _place_for(self, person: str) -> None:
        """Returns if there is a place. A connection that this person has lost must not be what takes the last one."""
        try:
            await self._starts.need_a_place(person)
        except No as no:
            if no.code == "full":
                await self.end(s.id for s in self._too_many(person, more=1))
            raise

    def _too_many(self, person: str, *, more: int) -> list[Session]:
        """The oldest sessions of a person that have to go, so that there can be some more."""
        known = self._store.sessions(self._clock()).values()
        mine = [s for s in known if s.person == person and s.gone is None and not s.is_void]
        return mine[: max(0, len(mine) + more - self._limits.sessions)]

    async def claim(self, device: Device, session: str) -> None:
        """A device says which session it has opened."""
        if not self._store.begin(session, device, self._clock(), counted=self._limits.least):
            raise No(404, "no_such_session")
        self._strange.pop(session, None)
        await self.end(s.id for s in self._too_many(device.person, more=0))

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

    def _is_used_up(self, person: str, now: float) -> bool:
        used, limits = self._store.used(person, now), self._limits
        return used.open >= limits.minutes_a_day * 60 or used.connected >= limits.connected_minutes_a_day * 60

    async def _look(self) -> None:
        asked = self._clock()
        seen = await self._platform.look()
        now = self._clock()
        for session in self._store.sessions(now).values():
            if session.is_void and session.id in seen.live:
                self._store.begin_late(session, now, counted=self._limits.least)
        self._count(self._store.sessions(now), seen, now)
        known = self._store.sessions(now)
        self._strange = {name: self._strange.get(name, now) for name in seen.live - known.keys()}
        await self.end(self._unwelcome(known, seen.live, now))
        await self._forget(known, asked, now)
        self._store.tidy(now)

    async def _forget(self, known: dict[str, Session], asked: float, now: float) -> None:
        # A session that was claimed a moment ago may not be in the list yet, and a grant works for a minute.
        settled = asked - self._limits.claim - GRANT_SECONDS
        never = [s for s in known.values() if s.seen is None and s.begun < settled]
        await asyncio.gather(*[self._give_back(s) for s in never if s.given and not s.is_void][:AT_ONCE])
        out = {s.id for s in never if not s.given or (s.is_void and s.begun < now - LATE)}
        over = {s.id for s in known.values() if s.gone is not None and now - s.gone >= LAST_REPORT}
        self._store.ended(out | over)
        self._reports = {name: report for name, report in self._reports.items() if name in known}

    async def _give_back(self, session: Session) -> None:
        """What the grant has cost, if it opened nothing: the network was away, for example, or the server full.

        Only the platform is believed here. A name that a device has made up would otherwise be a way to pay nothing.
        """
        try:
            was_open = session.id in self._reports or await self._platform.was_open(session.id)
        except Unreachable as error:
            log.warning("it is not known yet whether a grant has opened a session: %s", error)
            return
        if was_open:  # too short to be seen here
            self._store.ended({session.id})
        else:
            self._store.give_back(session, connected=self._limits.least)

    def _count(self, known: dict[str, Session], seen: Seen, now: float) -> None:
        # After a pause of this service, only a little connected time is counted, in favour of the person.
        passed = min(now - self._looked, 6 * self._limits.look) if self._looked is not None else 0.0
        self._looked = now
        self._reports = {**self._reports, **seen.reports}
        for session in known.values():
            live = session.id in seen.live
            if session.gone is None and (live or session.seen is not None):
                self._store.saw(session.id, now, live=live)
                beyond = now - session.begun - self._limits.least  # what came before is paid already
                self._store.add_use(session.person, now, connected=max(0.0, min(passed, beyond)))
            if live or session.seen is not None or session.id in self._reports:
                self._store.count_open(session, self._open(session, now), now)

    def _open(self, session: Session, now: float) -> float:
        """The seconds with an open request, by the word of the server. Without it, all of the session."""
        end = now if session.gone is None else session.gone
        report = self._reports.get(session.id)
        if report is None or (not report.over and report.at > end + AHEAD):
            return max(self._limits.least, end - session.begun)
        return report.until(end)

    def _unwelcome(self, known: dict[str, Session], live: frozenset[str], now: float) -> list[str]:
        unclaimed = [name for name, since in self._strange.items() if now - since >= self._limits.claim]
        people: dict[str, list[Session]] = {}
        for session in known.values():  # the oldest first
            if session.id in live:
                people.setdefault(session.person, []).append(session)
        too_many = [s.id for own in people.values() for s in own[: max(0, len(own) - self._limits.sessions)]]
        over = {person for person in people if self._is_used_up(person, now)}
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
