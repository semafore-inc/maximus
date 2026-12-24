"""The door in front of the live server: it lets in only those who know the token.

semafore has no sign-in of its own. So it listens where only this computer can reach it, and this door listens
in its place. It reads the first request of a connection and passes the connection on if the token is right.
Then it reads the name of the new session, because only sessions that came this way are served. After that it
only carries bytes.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import logging
from collections.abc import Callable

import semafore as sf

from .app import MaximusAgent
from .guests import Guests, answer_of
from .settings import BadSettings, Door

log = logging.getLogger("maximus.door")

HEAD_BYTES = 16 * 1024
HEAD_SECONDS = 10.0
#: Connections that have not shown a token yet. When there are more, the oldest has to go: whoever knows the
#: token shows it at once.
STRANGERS = 100
_CHUNK = 64 * 1024

_OK = b"HTTP/1.1 200 OK\r\ncontent-type: text/plain\r\ncontent-length: 3\r\nconnection: close\r\n\r\nok\n"
_NO = b"HTTP/1.1 %s\r\ncontent-length: 0\r\nconnection: close\r\n\r\n"
_UNAUTHORIZED = _NO % b"401 Unauthorized\r\nwww-authenticate: Bearer"
_BAD = _NO % b"400 Bad Request"
_NOT_FOUND = _NO % b"404 Not Found"


def is_only_here(host: str) -> bool:
    """Whether only programs on this computer can reach this address."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # a name can stand for any address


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
        """Whether this asks for a WebSocket and brings nothing else that could hide a second request."""
        upgrade = [value.lower() for value in self.all("upgrade")]
        body = self.all("content-length") + self.all("transfer-encoding")
        return self.method == "GET" and upgrade == ["websocket"] and not body


def _digest(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).digest()


class Doorkeeper:
    """Answers new connections. ``token`` is kept only as a digest."""

    def __init__(self, token: str, port: int, guests: Guests) -> None:
        self._expected = _digest(token)
        self._port = port
        self._guests = guests
        self._strangers: tuple[asyncio.StreamWriter, ...] = ()  # the oldest first
        self._all: frozenset[asyncio.StreamWriter] = frozenset()

    def close(self) -> None:
        """Ends every connection at once."""
        for writer in self._all:
            writer.transport.abort()

    def _make_room(self) -> None:
        for writer in self._strangers[: max(0, len(self._strangers) - STRANGERS + 1)]:
            log.warning("dropped a connection that showed no token, because there are too many")
            writer.transport.abort()
        self._strangers = self._strangers[-(STRANGERS - 1) :] if STRANGERS > 1 else ()

    def _knows(self, head: _Head) -> bool:
        given = head.all("authorization")
        scheme, _, token = given[0].partition(" ") if len(given) == 1 else ("", "", "")
        # Digests have one length, so the time says nothing about the token or how long it is.
        same = hmac.compare_digest(_digest(token.strip()), self._expected)
        return same and scheme.lower() == "bearer"

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection, from its first byte to its last."""
        self._all = self._all | {writer}
        self._make_room()
        self._strangers = (*self._strangers, writer)
        try:
            raw, refusal = await self._first_request(reader)
            self._strangers = tuple(w for w in self._strangers if w is not writer)
            if raw is None:
                await _reply(writer, refusal)
            else:
                await self._pass_on(raw, reader, writer)
        except (OSError, asyncio.IncompleteReadError):
            log.debug("a connection ended early")
        finally:
            self._strangers = tuple(w for w in self._strangers if w is not writer)
            self._all = self._all - {writer}
            writer.close()

    async def _first_request(self, reader: asyncio.StreamReader) -> tuple[bytes | None, bytes]:
        """The request to pass on, or ``None`` and the answer to give instead."""
        try:
            async with asyncio.timeout(HEAD_SECONDS):
                raw = await reader.readuntil(b"\r\n\r\n")
            head = _Head(raw)
        except (TimeoutError, ValueError, asyncio.LimitOverrunError):
            return None, _BAD
        if head.method == "GET" and head.path == "/health":
            return None, _OK  # says nothing but that the program runs
        if not self._knows(head):
            log.warning("refused a connection without the right token")
            return None, _UNAUTHORIZED
        return (raw, b"") if head.opens_a_socket else (None, _NOT_FOUND)

    async def _pass_on(self, raw: bytes, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        inner_reader, inner_writer = await asyncio.open_connection("127.0.0.1", self._port)
        inner_writer.write(raw)
        ways = [
            asyncio.create_task(_carry(reader, inner_writer)),
            asyncio.create_task(self._carry_out(inner_reader, writer)),
        ]
        try:
            # When one side is gone, the other has nobody to talk to.
            await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for way in ways:
                way.cancel()
            await asyncio.gather(*ways, return_exceptions=True)
            inner_writer.close()

    async def _carry_out(self, inner: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """What the runtime answers. The device can say nothing in a session before it knows the name."""
        names: list[str] = []

        def found(name: str) -> None:
            names.append(name)
            self._guests.let_in(name)

        try:
            with contextlib.suppress(OSError):
                async with contextlib.aclosing(answer_of(inner, found)) as pieces:
                    async for piece in pieces:
                        writer.write(piece)
                        await writer.drain()
                if not names:
                    log.warning("the runtime opened no session for a connection")
                await _carry(inner, writer)
        finally:
            for name in names:
                self._guests.left(name)


async def _reply(writer: asyncio.StreamWriter, answer: bytes) -> None:
    writer.write(answer)
    await writer.drain()


async def _carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(_CHUNK):
            writer.write(data)
            await writer.drain()


async def serve(
    agent: MaximusAgent, host: str, port: int, door: Door, *, ready: Callable[[int], None] | None = None
) -> None:
    """Serves ``agent`` until cancelled. With a token, only behind the door. ``ready`` is told the port."""
    check(host, door)
    if door.token is None:
        await sf.serve(agent, host=host, port=port, ready=lambda s: ready(s.port) if ready else None)
        return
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
        keeper = Doorkeeper(door.token, await inside, agent.guests)
        async with await asyncio.start_server(keeper.answer, host, port, limit=HEAD_BYTES) as outside:
            bound = outside.sockets[0].getsockname()[1]
            log.info("listening on %s port %d, for those who know the token", host, bound)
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
