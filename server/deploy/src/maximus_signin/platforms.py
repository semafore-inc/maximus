"""Where the sessions run: on Semafore, or on a server of your own. Both give grants, list sessions and end them."""

from __future__ import annotations

import logging
import re
import secrets
import time
from base64 import b64encode
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

import httpx
import jwt

from .errors import Unreachable
from .reports import Report, from_answer, from_output

log = logging.getLogger("maximus.signin")

_NAME = re.compile(r"[A-Za-z0-9_-]{16,128}")
_PAGES = 100
#: How long after the last session its report may still arrive.
LAST_WORDS = 120.0
#: How long to wait in line at once, in seconds. Shorter than what lies between us and a gateway may allow.
IN_LINE = 25
#: For how long a copy that found no machine is taken as one that finds none now, in seconds.
BLOCKED = 180
#: The longest that a session lasts which was only opened to wait in line, in seconds.
LEAVE = 5


@dataclass(frozen=True)
class Grant:
    """Opens one session, once, within a minute."""

    url: str
    token: str
    expires_at: str | int
    session: str | None  #: The name of the session, where it is known before it opens.


@dataclass(frozen=True)
class Seen:
    """The open sessions, and what the server says about them and about those that were open a moment ago."""

    live: frozenset[str]
    reports: Mapping[str, Report] = field(default_factory=dict)


class State(Enum):
    """Whether somebody new can come."""

    FREE = "there is a place"
    STARTING = "a copy starts, or would if somebody waited for it"
    FULL = "every place is taken, and there may be no more copies"
    BLOCKED = "no copy can start for now, but somebody has to wait for one, or none is tried"
    BROKEN = "somebody has to help: the server failed too often to start, or it was paused"


@dataclass(frozen=True)
class Room:
    """The places for sessions."""

    state: State
    since: float | None = None  #: When the copy that comes began to start, if that is known.


class Platform(Protocol):
    """What the service needs from the place where sessions run."""

    async def grant(self, seconds: int) -> Grant:
        """A grant for a session of at most this long."""
        ...

    async def look(self) -> Seen:
        """All open sessions of this app. A report that cannot be had is left out."""
        ...

    async def end(self, session: str) -> None:
        """Ends a session. One that is over already is no error."""
        ...

    async def room(self) -> Room:
        """Whether there is a place now."""
        ...

    async def wait_for_a_place(self) -> bool:
        """Waits for a while, which is what makes the platform start a copy. ``True`` if there is a place."""
        ...

    async def was_open(self, session: str) -> bool:
        """Whether a session of this name has ever begun."""
        ...

    async def close(self) -> None:
        """Closes the connections."""
        ...


class Semafore:
    """The public interface of a Semafore control plane.

    It takes four service keys, each for one app and one task, so that none can do more than it must. They are
    read from files at every use. So a key can be replaced while the service runs, which is needed before it expires.
    """

    def __init__(
        self, api: str, gateway: str, org: str, app: str, keys: Path, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        for part in (org, app):
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", part):
                raise ValueError("the name of an organization or an app is not valid")
        self._org = f"{api.rstrip('/')}/v1/orgs/{org}"
        self._app = app
        self._url = f"{gateway.rstrip('/')}/v1/apps/{app}/sessions"
        self._keys = keys
        self._last_open = float("-inf")
        self._http = httpx.AsyncClient(transport=transport, timeout=10, trust_env=False)

    async def look(self) -> Seen:
        """See :class:`Platform`. The server cannot call us, so its reports are read from its output."""
        live = await self._live()
        now = time.monotonic()
        self._last_open = now if live else self._last_open
        if now - self._last_open > LAST_WORDS:
            return Seen(live)
        try:
            copies = await self._ask("GET", f"{self._org}/apps/{self._app}/logs", "logs")
        except Unreachable as error:
            log.warning("no report of open requests, so all time counts as that: %s", error)
            return Seen(live)
        return Seen(live, from_output(copies))

    async def grant(self, seconds: int) -> Grant:
        """See :class:`Platform`."""
        path = f"{self._org}/apps/{self._app}/session-grants"
        data = await self._ask("POST", path, "mint", json={"max_duration_s": seconds})
        try:
            name = data.get("session_id")  # an older platform does not say it
            known = name if isinstance(name, str) and _NAME.fullmatch(name) else None
            return Grant(self._url, str(data["token"]), str(data["expires_at"]), known)
        except (KeyError, TypeError, AttributeError):
            raise Unreachable("the platform sent no grant") from None

    async def room(self) -> Room:
        """See :class:`Platform`."""
        app = await self._ask("GET", f"{self._org}/apps/{self._app}", "list", params={"view": "runtime"})
        try:
            return _room(app, time.time())
        except (KeyError, TypeError, AttributeError, ValueError):
            raise Unreachable("the platform sent an unknown state of the app") from None

    async def wait_for_a_place(self) -> bool:
        """See :class:`Platform`. Opens a session as an app would, and leaves as soon as it is let in."""
        grant = await self.grant(LEAVE)
        headers = {
            "Authorization": f"Bearer {grant.token}",
            "Connection": "Upgrade",
            "Upgrade": "websocket",
            "Sec-WebSocket-Version": "13",
            "Sec-WebSocket-Key": b64encode(secrets.token_bytes(16)).decode(),
            "Sema-Max-Wait-Ms": str(IN_LINE * 1000),
        }
        patience = httpx.Timeout(10, read=IN_LINE + 10)
        try:
            url = re.sub("^ws", "http", grant.url)
            async with self._http.stream("GET", url, headers=headers, timeout=patience) as answer:
                status = answer.status_code
        except httpx.HTTPError as error:
            raise Unreachable(f"the gateway did not answer: {type(error).__name__}") from None
        if status not in (101, 429, 503):
            raise Unreachable(f"the gateway answered {status}")
        return status == 101

    async def was_open(self, session: str) -> bool:
        """See :class:`Platform`."""
        path = f"{self._org}/sessions/{session}"
        found = await self._ask("GET", path, "list", missing_is_fine=True, params={"app": self._app})
        if not isinstance(found, dict):
            raise Unreachable("the platform sent an unknown session")
        return found.get("started_at") is not None

    async def _live(self) -> frozenset[str]:
        names: set[str] = set()
        cursor: str | None = None
        for _ in range(_PAGES):
            query = {"app": self._app, "state": "live", **({"cursor": cursor} if cursor else {})}
            page = await self._ask("GET", f"{self._org}/sessions", "list", params=query)
            try:
                # Asked for again here, because the ones that nobody claims are ended.
                names |= {str(row["id"]) for row in page["sessions"] if row["app"] == self._app}
                cursor = page.get("next")
            except (KeyError, TypeError, AttributeError):
                raise Unreachable("the platform sent an unknown list") from None
            if not cursor:
                return frozenset(names)
        raise Unreachable("the platform's list has no end")

    async def end(self, session: str) -> None:
        """See :class:`Platform`."""
        if _NAME.fullmatch(session):
            path = f"{self._org}/apps/{self._app}/sessions/{session}/end"
            await self._ask("POST", path, "end", missing_is_fine=True)

    async def close(self) -> None:
        """See :class:`Platform`."""
        await self._http.aclose()

    async def _ask(self, method: str, url: str, key: str, *, missing_is_fine: bool = False, **options: Any) -> Any:
        try:
            secret = (self._keys / key).read_text("ascii").strip()
        except (OSError, ValueError):
            raise Unreachable(f"the key {key} cannot be read") from None
        try:
            answer = await self._http.request(method, url, headers={"Authorization": f"Bearer {secret}"}, **options)
            found = answer.json() if answer.content else {}
        except (httpx.HTTPError, ValueError) as error:
            raise Unreachable(f"the platform did not answer: {type(error).__name__}") from None
        if missing_is_fine and answer.status_code in (404, 409):
            return {}
        if not answer.is_success or not isinstance(found, dict):
            raise Unreachable(f"the platform answered {answer.status_code} to {key}")
        return found.get("data", found)


def _room(app: Any, now: float) -> Room:
    """Reads Semafore's view of an app."""
    if app["admission_mode"] != "open":
        log.error("the app takes nobody, because it was paused, or its account has no credit")
        return Room(State.BROKEN)
    if int(app["available_slots"]) > 0:
        return Room(State.FREE)
    runtime = app["runtime"]
    active = {one["revision_id"]: one for one in runtime["revisions"] if one["active"]}
    if any(one.get("start_failed") is not None for one in active.values()):
        log.error("the server failed too often to start, so the platform has stopped trying")
        return Room(State.BROKEN)
    most = int(app["spec_summary"]["max_replicas"])
    if int(app["open_sessions"]) > 0 and int(app["ready_replicas"]) >= most:
        return Room(State.FULL)
    blocked = runtime.get("placement_blocked")  # it stays there until a copy is found, so an old one says nothing
    if blocked is not None and blocked["revision_id"] in active and now - _time(blocked["last_seen"]) < BLOCKED:
        log.error("the platform finds no machine for a copy")
        return Room(State.BLOCKED)
    coming = [one["start"] for one in runtime["allocations"] or () if one["revision_id"] in active and one.get("start")]
    times = [_time(one["started_at"]) for one in coming if one.get("admittable_seconds") is None]
    return Room(State.STARTING, min(times, default=None))


def _time(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


_OWN = {"free": State.FREE, "starting": State.STARTING, "full": State.FULL}


class OwnServer:
    """A server of your own with ``MAXIMUS_ENTRY=grants``. It holds the public half of our key."""

    def __init__(
        self,
        url: str,
        private_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._url = url
        self._base = re.sub(r"^ws", "http", url).removesuffix("/agent")
        self._key = private_key
        self._clock = clock
        self._http = httpx.AsyncClient(transport=transport, timeout=10, trust_env=False)

    def _sign(self, audience: str, **claims: object) -> str:
        now = int(self._clock())
        given = {"aud": audience, "iat": now, "exp": now + 60, **claims}
        return jwt.encode(given, self._key, algorithm="EdDSA")

    async def grant(self, seconds: int) -> Grant:
        """See :class:`Platform`."""
        name = secrets.token_hex(16)
        token = self._sign("maximus-session", jti=name, seconds=seconds)
        return Grant(self._url, token, int(self._clock()) + 60, name)

    async def look(self) -> Seen:
        """See :class:`Platform`."""
        asked = self._clock()
        answer = await self._ask("GET", "/control/sessions")
        try:
            found = answer.json()
            return Seen(frozenset(str(name) for name in found["sessions"]), from_answer(found, asked))
        except (ValueError, KeyError, TypeError):
            raise Unreachable("the server sent an unknown list") from None

    async def end(self, session: str) -> None:
        """See :class:`Platform`."""
        if _NAME.fullmatch(session):
            await self._ask("POST", f"/control/sessions/{session}/end")

    async def room(self) -> Room:
        """See :class:`Platform`. There is only one copy, and it starts by itself."""
        try:
            found = (await self._ask("GET", "/control/sessions")).json()
            state = _OWN[found["state"]]
            return Room(state, self._clock() - float(found["up_s"]) if state is State.STARTING else None)
        except (ValueError, KeyError, TypeError):
            raise Unreachable("the server did not say whether it has a place") from None

    async def wait_for_a_place(self) -> bool:
        """See :class:`Platform`. It starts by itself, so this only looks."""
        return (await self.room()).state is State.FREE

    async def was_open(self, session: str) -> bool:
        """See :class:`Platform`. The server reports each session for two minutes after its end."""
        return session in (await self.look()).reports

    async def close(self) -> None:
        """See :class:`Platform`."""
        await self._http.aclose()

    async def _ask(self, method: str, path: str) -> httpx.Response:
        signed = self._sign("maximus-control", jti=secrets.token_hex(16), act=f"{method} {path}")
        try:
            answer = await self._http.request(method, self._base + path, headers={"Authorization": f"Bearer {signed}"})
        except httpx.HTTPError as error:
            raise Unreachable(f"the server did not answer: {type(error).__name__}") from None
        if answer.status_code not in (200, 204, 404):
            raise Unreachable(f"the server answered {answer.status_code}")
        return answer
