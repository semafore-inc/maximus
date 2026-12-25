"""The only port of the container: health, load, control, and the sessions."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass

from maximus_server.guests import Guests

from . import heads
from .entry import Entry, GrantEntry, Guest, Refused
from .frames import AGAIN
from .meter import Meter
from .relay import NotOpened, Relay
from .shared import Places

log = logging.getLogger("maximus.hosting")

HEAD_BYTES = 16 * 1024
HEAD_SECONDS = 10.0
#: Connections that have not said yet what they want. When there are more, the oldest has to go.
STRANGERS = 200
SESSION_PATH = "/agent"

#: What a device is told if there is no place, as the contract says: why, and after how many seconds it asks again.
#: Nobody here knows how long a start takes.
STARTING, FULL = ("starting", 10), ("full", 15)
#: How long the last bytes may take to arrive after a connection is over.
LINGER = 1.0
_REASONS = {
    200: "OK",
    204: "No Content",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    409: "Conflict",
    429: "Too Many Requests",
    502: "Bad Gateway",
    503: "Service Unavailable",
}
_END = re.compile(r"/control/sessions/([A-Za-z0-9_-]{16,128})/end")


def reply(status: int, body: Mapping[str, object] | None = None, *, wait: int | None = None) -> bytes:
    """A complete answer, after which the connection is closed."""
    data = b"" if body is None else json.dumps(body, separators=(",", ":")).encode()
    lines = [f"HTTP/1.1 {status} {_REASONS[status]}", "connection: close", "cache-control: no-store"]
    lines += ["content-type: application/json"] if data else []
    lines += [] if status == 204 else [f"content-length: {len(data)}"]
    lines += ["www-authenticate: Bearer"] if status == 401 else []
    lines += [f"retry-after: {wait}"] if wait is not None else []
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + data


def _not_now(why: str, seconds: int) -> bytes:
    """Tells a device that there is no place for it yet."""
    body = {"ok": False, "data": {"ask_again_s": seconds, "ready_in_s": None}, "error": why}
    return reply(503, body, wait=seconds)


async def _close(writer: asyncio.StreamWriter) -> None:
    """Closes a connection, also if the other side never takes what still waits for it."""
    writer.close()
    try:
        async with asyncio.timeout(LINGER):
            await writer.wait_closed()
    except (OSError, TimeoutError):
        log.debug("cut a connection that did not close")
    finally:
        writer.transport.abort()


@dataclass(frozen=True, eq=False)
class _Open:
    relay: Relay
    name: str | None
    inside: str  #: Its name at the runtime: a long random one, which nobody else can know.


class Front:
    """Answers every connection from outside."""

    def __init__(
        self,
        entry: Entry,
        places: Places,
        guests: Guests,
        meter: Meter,
        *,
        port: int,
        idle: float | None = None,
        rest: float | None = 1800,
    ) -> None:
        self._born = time.monotonic()
        self.serving = False  #: Whether the model answers and new sessions are welcome.
        self._entry = entry
        self._places = places
        self._guests = guests
        self._port = port
        self._idle = idle
        self._meter = meter
        self._rest = rest
        self._strangers: tuple[asyncio.StreamWriter, ...] = ()  # the oldest first
        self._open: frozenset[_Open] = frozenset()
        self._empty = asyncio.Event()
        self._empty.set()

    @property
    def sessions(self) -> int:
        """How many are open."""
        return len(self._open)

    def end_all(self, code: int, reason: str) -> None:
        """Closes every session, each between two of its messages."""
        for one in self._open:
            one.relay.end(code, reason)

    def make_room(self) -> None:
        """Ends the connection that has done nothing for the longest time, if every place is taken.

        So one place is always free for somebody who comes, unless everybody here has worked lately. The app connects
        again when it can, and waits if there is no place. Without a time to ``rest``, nobody has to go.
        """
        if self._rest is None or len(self._open) < self._places.total or any(one.relay.ending for one in self._open):
            return
        wanted = self._meter.quietest(self._rest)
        for one in self._open:
            if one.inside == wanted:
                log.info("ended a connection that did nothing, because every place is taken")
                one.relay.end(AGAIN, "making_room")

    async def empty(self) -> None:
        """Returns once no session is open."""
        await self._empty.wait()

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection, from its first byte to its last."""
        self._make_room()
        self._strangers = (*self._strangers, writer)
        try:
            head = await self._first_request(reader)
            self._forget(writer)
            answer = reply(400) if head is None else await self._route(head, reader, writer)
            if answer is not None:
                writer.write(answer)
                await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            log.debug("a connection ended early")
        finally:
            self._forget(writer)
            await _close(writer)

    def _make_room(self) -> None:
        for writer in self._strangers[: max(0, len(self._strangers) - STRANGERS + 1)]:
            log.warning("dropped a connection that said nothing, because there are too many")
            writer.transport.abort()
            self._forget(writer)

    def _forget(self, writer: asyncio.StreamWriter) -> None:
        self._strangers = tuple(w for w in self._strangers if w is not writer)

    async def _first_request(self, reader: asyncio.StreamReader) -> heads.Head | None:
        try:
            async with asyncio.timeout(HEAD_SECONDS):
                return heads.parse(await reader.readuntil(b"\r\n\r\n"))
        except (TimeoutError, ValueError, asyncio.LimitOverrunError):
            return None

    async def _route(
        self, head: heads.Head, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> bytes | None:
        """The answer to give, or ``None`` if the connection has been a session."""
        try:
            if head.path == SESSION_PATH and head.opens_a_socket:
                return await self._session(head, reader, writer)
            if head.method == "GET" and head.path == "/health":
                return reply(200 if self.serving else 503)  # says nothing about anybody
            if head.method == "GET" and head.path == "/load" and self._entry.behind_gateway:
                return reply(200, self._places.report(serving=self.serving))
            if head.path.startswith("/control/") and isinstance(self._entry, GrantEntry):
                return self._control(self._entry, head)
        except Refused as refused:
            log.warning("refused a connection: %s", refused)
            return reply(refused.status)
        return reply(404)

    def _control(self, entry: GrantEntry, head: heads.Head) -> bytes:
        """What the sign-in service may ask: who is here, and to end one of them."""
        entry.control(head)
        names = {one.name: one for one in self._open if one.name is not None}
        if head.method == "GET" and head.target == "/control/sessions":
            up = round(time.monotonic() - self._born, 1)
            state = "starting" if not self.serving else "free" if self._places.free else "full"
            return reply(200, {"sessions": sorted(names), "state": state, "up_s": up, **self._meter.report()})
        wanted = _END.fullmatch(head.target) if head.method == "POST" else None
        if wanted is None or (found := names.get(wanted[1])) is None:
            return reply(404)
        found.relay.end(1000, "ended_by_operator")
        return reply(204)

    async def _session(
        self, head: heads.Head, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> bytes | None:
        if not self.serving and not self._entry.behind_gateway:
            return _not_now(*STARTING)  # before the grant is looked at, so that it can be used again
        guest = self._entry.admit(head)
        if guest.session is not None and guest.session in {one.name for one in self._open}:
            raise Refused(409, "a session of this name is open")
        if not self.serving or not self._places.free:
            log.info("no place: %d of %d are taken", self._places.taken, self._places.total)
            # A gateway tries another copy of the server once.
            return reply(429, wait=2) if self._entry.behind_gateway else _not_now(*FULL)
        one = _Open(Relay(reader, writer, idle=self._idle), guest.session, self._guests.invite())
        self._meter.begin(one.inside, one.name)
        self._places.taken += 1
        self._open = self._open | {one}
        self._empty.clear()
        try:
            await self._carry(one, guest, head)
        finally:
            self._meter.end(one.inside)
            self._guests.left(one.inside)
            self._places.taken -= 1
            self._open = self._open - {one}
            if not self._open:
                self._empty.set()
        return None

    async def _carry(self, one: _Open, guest: Guest, head: heads.Head) -> None:
        def found(given: str) -> None:
            if given != one.inside:
                log.error("this version of semafore does not let the front name a session, so nobody is served")
                raise ConnectionError("the session has another name")

        try:
            request = heads.passed_on(head, SESSION_PATH, one.inside)
            await one.relay.run(request, self._port, found, seconds=guest.seconds)
        except NotOpened:
            raise Refused(502, "the runtime opened no session") from None
