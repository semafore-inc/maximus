"""Where the sessions run: on Semafore, or on a server of your own. Both give grants, list sessions and end them."""

from __future__ import annotations

import logging
import re
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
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
            return Grant(self._url, str(data["token"]), str(data["expires_at"]), None)
        except (KeyError, TypeError):
            raise Unreachable("the platform sent no grant") from None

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
