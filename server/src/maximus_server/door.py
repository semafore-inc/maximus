"""The door in front of the live server: it lets in only those who know the token, and no web page.

semafore has no sign-in of its own. So it listens where only this computer can reach it, and this door listens
in its place. It reads the first request of a connection. If the token is right, it asks the runtime for a
session in its own words, and lets the device speak only once that is open: the runtime answers other
requests too, which are not for outside. It gives the session a secret name, because only sessions that came
this way are served, and checks that the runtime took it. After that it only carries bytes.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import ipaddress
import logging
from collections import Counter
from collections.abc import AsyncGenerator, Callable, Coroutine
from typing import Any

import semafore as sf

from .app import MaximusAgent
from .guests import Guests, answer_of
from .settings import BadSettings, Door, is_only_here

log = logging.getLogger("maximus.door")

HEAD_BYTES = 16 * 1024
HEAD_SECONDS = 10.0
#: How long the runtime may take to open a session.
OPENING_SECONDS = 10.0
#: How long somebody may take nothing of what waits for them, and how long the rest may take at the end.
STALLED_SECONDS = 30.0
CLOSING_SECONDS = 2.0
#: How long a connection without a place may take to say that it continues a session that has one.
TRIAL_SECONDS = 10.0
#: The only address behind the door that a device needs. The runtime has others, for this computer alone.
PATH = "/agent"
#: How the runtime lets whoever stands before it name a session.
NAME_HEADER = "x-semaphore-resident-session"
#: Connections that have not sent their request yet. When there are more, one has to go: the oldest of whoever
#: has the most, because an app sends it at once.
STRANGERS = 100
_CHUNK = 64 * 1024

_OK = b"HTTP/1.1 200 OK\r\ncontent-type: text/plain\r\ncontent-length: 3\r\nconnection: close\r\n\r\nok\n"
_NO = b"HTTP/1.1 %s\r\ncontent-length: 0\r\nconnection: close\r\n\r\n"
_UNAUTHORIZED = _NO % b"401 Unauthorized\r\nwww-authenticate: Bearer"
_BAD = _NO % b"400 Bad Request"
_FORBIDDEN = _NO % b"403 Forbidden"
_FULL = _NO % b"503 Service Unavailable"
_NOT_FOUND = _NO % b"404 Not Found"
_NO_SESSION = _NO % b"502 Bad Gateway"


def check(host: str, door: Door) -> None:
    """Refuses to listen to others without a token, unless the operator has said so by name."""
    if door.token is None and not door.allow_everyone and not is_only_here(host):
        raise BadSettings(
            f"without a token, everybody who can reach {host} could use this server. Set MAXIMUS_TOKEN, "
            "or listen on 127.0.0.1. If something else checks who connects, set MAXIMUS_ALLOW_EVERYONE=yes"
        )


class _Head:
    """The first request of a connection."""

    def __init__(self, raw: bytes) -> None:
        first, *lines = raw.decode("latin-1").split("\r\n")
        self.method, self.path, _version = first.split(" ")
        pairs = [line.partition(":") for line in lines if line]
        if any(not colon or name != name.strip() or not name for name, colon, _ in pairs):
            raise ValueError("a header is not well formed")
        self._headers = [(name.lower(), value.strip()) for name, _, value in pairs]

    def all(self, name: str) -> list[str]:
        """Every value of a header."""
        return [value for key, value in self._headers if key == name]

    @property
    def opens_a_socket(self) -> bool:
        """Whether this is a whole request for a WebSocket. After any other, the runtime waits for more."""
        upgrade = [value.lower() for value in self.all("upgrade")]
        connection = [part.strip().lower() for value in self.all("connection") for part in value.split(",")]
        body = self.all("content-length") + self.all("transfer-encoding")
        keys = self.all("sec-websocket-key")
        whole = len(keys) == 1 and _is_key(keys[0]) and self.all("sec-websocket-version") == ["13"]
        asks = self.method == "GET" and upgrade == ["websocket"] and "upgrade" in connection
        return asks and whole and not body

    def for_the_runtime(self, name: str) -> bytes:
        """The request that goes on. Nothing of what the device wrote is in it, except the key.

        Its other headers stay here. One could name the session of somebody else, and one is the token.
        ``name`` is the one that the door has chosen.
        """
        (key,) = self.all("sec-websocket-key")
        return (
            f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {key}\r\n{NAME_HEADER}: {name}\r\n\r\n"
        ).encode("ascii")


def _is_key(text: str) -> bool:
    """Whether this is a WebSocket key: sixteen bytes in base64, written in the one right way."""
    try:
        key = base64.b64decode(text, validate=True)
    except ValueError:
        return False
    return len(key) == 16 and base64.b64encode(key).decode("ascii") == text


def _digest(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).digest()


def _whose(writer: asyncio.StreamWriter) -> str:
    """The address that a connection comes from."""
    peer = writer.get_extra_info("peername")
    return str(peer[0]) if peer else ""


def _network(address: str) -> str:
    """What counts as one address. Whoever has one of IPv6 has at least the 2^64 that begin like it."""
    try:
        found = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:
        return address
    if isinstance(found, ipaddress.IPv4Address):
        return str(found)
    if found.ipv4_mapped is not None:
        return str(found.ipv4_mapped)
    return str(ipaddress.ip_network((found, 64), strict=False))


class Doorkeeper:
    """Answers new connections. The token is kept only as a digest. Without one, every program may come in."""

    def __init__(self, entry: Door, port: int, guests: Guests) -> None:
        self._expected = None if entry.token is None else _digest(entry.token)
        self._entry = entry
        self._port = port
        self._guests = guests
        self._strangers: tuple[asyncio.StreamWriter, ...] = ()  # the oldest first
        self._all: frozenset[asyncio.StreamWriter] = frozenset()  # until they are really closed
        self._closed = False

    def close(self) -> None:
        """Ends every connection at once, also one that comes only now."""
        self._closed = True
        for writer in self._all:
            writer.transport.abort()

    def _make_room(self) -> None:
        while len(self._strangers) >= STRANGERS:
            (crowd, _), *_ = Counter(map(_whose, self._strangers)).most_common(1)
            oldest = next(w for w in self._strangers if _whose(w) == crowd)
            log.warning("dropped a connection that sent nothing, because there are too many")
            oldest.transport.abort()
            self._strangers = tuple(w for w in self._strangers if w is not oldest)

    def _knows(self, head: _Head) -> bool:
        if self._expected is None:
            return True  # the operator has said so by name
        given = head.all("authorization")
        scheme, _, token = given[0].partition(" ") if len(given) == 1 else ("", "", "")
        # Digests have one length, so the time says nothing about the token or how long it is.
        same = hmac.compare_digest(_digest(token.strip()), self._expected)
        return same and scheme.lower() == "bearer"

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection, from its first byte to its last."""
        if self._closed:
            writer.transport.abort()
            return
        self._all = self._all | {writer}
        self._make_room()
        self._strangers = (*self._strangers, writer)
        try:
            head, refusal = await self._first_request(reader)
            self._strangers = tuple(w for w in self._strangers if w is not writer)
            name = self._invite(head, writer) if head is not None else None
            if head is None or name is None:
                await _send(writer, refusal or _FULL)
                return
            trial = asyncio.get_running_loop().call_later(TRIAL_SECONDS, self._guests.time_is_up, name)
            try:
                await self._pass_on(head, name, reader, writer)
            finally:
                trial.cancel()
                self._guests.left(name)
        except (OSError, asyncio.IncompleteReadError):
            log.debug("a connection ended early")
        finally:
            self._strangers = tuple(w for w in self._strangers if w is not writer)
            await _let_go(writer)
            self._all = self._all - {writer}

    def _comes_from(self, head: _Head, writer: asyncio.StreamWriter) -> str:
        """The address of the device. Of those that a proxy passes on, only the last one is its own."""
        passed_on = ",".join(head.all("x-forwarded-for")).rpartition(",")[2].strip()
        if self._entry.behind_proxy and passed_on:
            return _network(passed_on)
        return _network(_whose(writer))

    def _invite(self, head: _Head, writer: asyncio.StreamWriter) -> str | None:
        """A name for a new session, or ``None`` if there is no place.

        If somebody at this address has a session, this may be the same device, whose network went away. It
        says so only once its session is open, so one at a time gets the chance.
        """
        address, seated = self._comes_from(head, writer), self._guests.addresses()
        crowded = seated.count(address) >= self._entry.most_each
        full = crowded or len(seated) >= self._entry.most_sessions
        if crowded:
            hint = "" if self._entry.behind_proxy else ". Behind a proxy, set MAXIMUS_BEHIND_PROXY=yes"
            log.warning(
                "%d sessions are open from one address, which is the most%s", seated.count(address), hint
            )
        elif full:
            log.warning("%d sessions are open, which is the most", len(seated))
        if full and (address not in seated or address in self._guests.addresses(on_trial=True)):
            log.warning("refused a session")
            return None
        return self._guests.invite(address, on_trial=full, send_away=writer.transport.abort)

    async def _first_request(self, reader: asyncio.StreamReader) -> tuple[_Head | None, bytes]:
        """The request to pass on, or ``None`` and the answer to give instead."""
        try:
            async with asyncio.timeout(HEAD_SECONDS):
                raw = await reader.readuntil(b"\r\n\r\n")
            head = _Head(raw)
        except (TimeoutError, ValueError, asyncio.LimitOverrunError):
            return None, _BAD
        if head.method == "GET" and head.path == "/health":
            return None, _OK  # says nothing but that the program runs, so a web page may ask as well
        if head.all("origin"):  # every browser says so by itself, and no app does
            log.warning("refused a web page")
            return None, _FORBIDDEN
        if not self._knows(head):
            log.warning("refused a connection without the right token")
            return None, _UNAUTHORIZED
        if head.path != PATH or not head.opens_a_socket:
            return None, _NOT_FOUND
        return head, b""

    async def _pass_on(
        self, head: _Head, name: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Opens a session, and carries its bytes until one side is gone.

        Before the runtime has opened it, whatever the device sends would be another request, and could reach
        what is only for this computer, such as the sessions of others. So nothing of that is passed on.
        """
        inner_reader, inner_writer = await asyncio.open_connection("127.0.0.1", self._port)

        def found(given: str) -> None:
            if given != name:
                log.error(
                    "this version of semafore does not let the door name a session, so nobody is served"
                )
                raise ConnectionError("the session has another name")

        early = asyncio.create_task(reader.read(_CHUNK))
        try:
            inner_writer.write(head.for_the_runtime(name))
            async with contextlib.aclosing(answer_of(inner_reader, found)) as pieces:
                opened = await _opening(pieces)
                if early.done():
                    log.warning("refused a connection that did not wait for its session")
                    await _send(writer, _BAD)
                elif opened is None:
                    log.warning("the runtime opened no session for a connection")
                    await _send(writer, _NO_SESSION)
                else:
                    await _send(writer, opened)
                    await _either(
                        _carry_in(early, reader, inner_writer), _carry_out(pieces, inner_reader, writer)
                    )
        finally:
            early.cancel()
            await asyncio.gather(early, return_exceptions=True)
            inner_writer.close()


async def _opening(pieces: AsyncGenerator[bytes, None]) -> bytes | None:
    """The runtime's first answer, if it opened a session."""
    with contextlib.suppress(TimeoutError, StopAsyncIteration):
        async with asyncio.timeout(OPENING_SECONDS):
            first = await anext(pieces)
        if first.startswith(b"HTTP/1.1 101 ") and first.endswith(b"\r\n\r\n"):
            return first
    return None


async def _either(*ways: Coroutine[Any, Any, None]) -> None:
    """When one side is gone, the other has nobody to talk to."""
    tasks = [asyncio.create_task(way) for way in ways]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _send(writer: asyncio.StreamWriter, data: bytes) -> None:
    """Raises ``TimeoutError``, which is an ``OSError``, if the other side takes nothing any more."""
    writer.write(data)
    async with asyncio.timeout(STALLED_SECONDS):
        await writer.drain()


async def _let_go(writer: asyncio.StreamWriter) -> None:
    """Closes a connection. What was sent last may still arrive, but nobody keeps it open by not reading."""
    writer.close()
    try:
        async with asyncio.timeout(CLOSING_SECONDS):
            await writer.wait_closed()
    except OSError:
        log.debug("a connection was cut, because the other side took nothing or was gone")
    finally:
        writer.transport.abort()


async def _carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(_CHUNK):
            await _send(writer, data)


async def _carry_in(
    first: asyncio.Task[bytes], reader: asyncio.StreamReader, inner: asyncio.StreamWriter
) -> None:
    """What the device says, once its session is open."""
    with contextlib.suppress(OSError):
        if data := await first:
            await _send(inner, data)
            await _carry(reader, inner)


async def _carry_out(
    pieces: AsyncGenerator[bytes, None], inner: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    """What the runtime answers. It ends if the session did not get its name."""
    with contextlib.suppress(OSError):
        async for piece in pieces:
            await _send(writer, piece)
        await _carry(inner, writer)


async def serve(
    agent: MaximusAgent, host: str, port: int, door: Door, *, ready: Callable[[int], None] | None = None
) -> None:
    """Serves ``agent`` behind the door until cancelled. ``ready`` gets the port."""
    check(host, door)
    agent.guests.only_through_the_door()
    inside: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    serving = asyncio.create_task(
        sf.serve(agent, host="127.0.0.1", port=0, ready=lambda s: inside.set_result(s.port))
    )
    try:
        serving.add_done_callback(lambda _: inside.done() or inside.cancel())
        try:
            await inside
        except asyncio.CancelledError:
            if serving.done():
                await serving  # says why it could not start
            raise
        keeper = Doorkeeper(door, await inside, agent.guests)
        async with await asyncio.start_server(keeper.answer, host, port, limit=HEAD_BYTES) as outside:
            bound = outside.sockets[0].getsockname()[1]
            whom = "everybody who can reach it" if door.token is None else "those who know the token"
            log.info("listening on %s port %d, for %s", host, bound, whom)
            if ready is not None:
                ready(bound)
            try:
                await serving
            finally:
                keeper.close()  # or the end would wait for everybody who is still connected
    finally:
        serving.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serving
