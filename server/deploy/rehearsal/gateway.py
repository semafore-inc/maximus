"""A stand-in for Semafore's control plane and gateway, on one port. It follows what their public documents promise.

Grants open one session, once, within a minute. A session goes to a copy of the server that has room, and to
another one if that says 429. A deployment starts new copies, sends new sessions to them, and lets old ones go on.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from maximus_hosting import heads

KEYS = {"mint": "key-to-mint", "list": "key-to-list", "end": "key-to-end", "logs": "key-to-logs"}
ORG, APP = "org-1", "maximus"
_END = re.compile(rf"/v1/orgs/{ORG}/apps/{APP}/sessions/([a-z0-9]+)/end")
_CHUNK = 64 * 1024


@dataclass(eq=False)
class Copy:
    """One running container."""

    port: int
    revision: int
    sessions: set[str] = field(default_factory=set)
    said: Callable[[], str] = str  #: The end of its output.


class Gateway:
    """Use :meth:`serve`, then add copies."""

    def __init__(self, places: int = 8) -> None:
        self.port = 0
        self.places = places
        self.copies: list[Copy] = []
        self.live: dict[str, Callable[[], None]] = {}
        self._grants: dict[str, float] = {}

    @property
    def url(self) -> str:
        """Where both parts listen."""
        return f"http://127.0.0.1:{self.port}"

    async def serve(self) -> asyncio.Server:
        """Starts to listen."""
        server = await asyncio.start_server(self._answer, "127.0.0.1", 0)
        self.port = server.sockets[0].getsockname()[1]
        return server

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError, asyncio.IncompleteReadError):
            head = heads.parse(await reader.readuntil(b"\r\n\r\n"))
            if head.path == f"/v1/apps/{APP}/sessions":
                await self._session(head, reader, writer)
            else:
                size = int((head.all("content-length") or ("0",))[0])
                status, data = self._control(head, await reader.readexactly(size))
                body = json.dumps({"ok": status < 300, "data": data}).encode()
                writer.write(f"HTTP/1.1 {status} X\r\ncontent-length: {len(body)}\r\n\r\n".encode() + body)
                await writer.drain()
        writer.close()

    def _control(self, head: heads.Head, body: bytes) -> tuple[int, object]:
        def may(key: str) -> bool:
            return head.bearer == KEYS[key]

        if head.method == "POST" and head.path == f"/v1/orgs/{ORG}/apps/{APP}/session-grants" and may("mint"):
            token = f"sg_{secrets.token_urlsafe(32)}"
            self._grants[token] = time.monotonic() + 60
            return 201, {"token": token, "expires_at": "soon", "max_duration_s": json.loads(body)["max_duration_s"]}
        if head.method == "GET" and head.path == f"/v1/orgs/{ORG}/sessions" and may("list"):
            rows = [{"id": name, "app": APP, "state": "connected"} for name in self.live]
            return 200, {"sessions": rows, "next": None}
        if head.method == "GET" and head.path == f"/v1/orgs/{ORG}/apps/{APP}/logs" and may("logs"):
            return 200, [{"replica_id": str(n), "tail": copy.said()} for n, copy in enumerate(self.copies)]
        if head.method == "POST" and (wanted := _END.fullmatch(head.path)) and may("end"):
            if (cut := self.live.get(wanted[1])) is None:
                return 404, {}
            cut()
            return 200, {}
        return 403, {}

    async def _session(self, head: heads.Head, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._grants.pop(head.bearer or "", 0) < time.monotonic():
            writer.write(b"HTTP/1.1 401 X\r\ncontent-length: 0\r\n\r\n")
            return
        name = secrets.token_hex(16)
        newest = max((copy.revision for copy in self.copies), default=0)
        fitting = [c for c in self.copies if c.revision == newest and len(c.sessions) < self.places]
        for copy in fitting[:2]:
            if await self._try(copy, name, head, reader, writer):
                return
        writer.write(b"HTTP/1.1 503 X\r\nretry-after: 2\r\ncontent-length: 0\r\n\r\n")

    async def _try(
        self, copy: Copy, name: str, head: heads.Head, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> bool:
        """Whether this copy took the session. If so, returns when it is over."""
        copy.sessions.add(name)
        inner: asyncio.StreamWriter | None = None
        try:
            answers, inner = await asyncio.open_connection("127.0.0.1", copy.port)
            inner.write(heads.passed_on(head, "/agent", name, header=heads.SESSION_HEADER))
            first = await answers.readuntil(b"\r\n\r\n")
            if b" 101 " not in first.partition(b"\r\n")[0]:
                return False
            self.live[name] = writer.transport.abort
            writer.write(first[:-2] + f"X-Semaphore-Session-ID: {name}\r\n\r\n".encode())
            ways = [asyncio.create_task(_carry(reader, inner)), asyncio.create_task(_carry(answers, writer))]
            await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
            for way in ways:
                way.cancel()
            return True
        except (OSError, asyncio.IncompleteReadError):
            return False
        finally:
            copy.sessions.discard(name)
            self.live.pop(name, None)
            if inner is not None:
                inner.close()


async def _carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(_CHUNK):
            writer.write(data)
            await writer.drain()
