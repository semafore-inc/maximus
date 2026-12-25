"""A stand-in for Semafore's control plane and gateway, on one port. It follows what their public documents promise.

Grants open one session, once, within a minute. A session goes to a copy of the server that has room, and to
another one if that says 429. A deployment starts new copies, sends new sessions to them, and lets old ones go on.
A session that finds no place can wait in line, and that is what starts a copy where none is.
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
_ONE = re.compile(rf"/v1/orgs/{ORG}/sessions/([a-z0-9]+)")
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
        self.most = 1  #: How many copies there may be.
        self.names = True  #: Whether a grant comes with the name of its session. An older platform keeps that back.
        self.paused = False
        self.failed = False  #: Whether the server failed too often to start.
        self.blocked: str | None = None  #: When it last found no machine for a copy.
        self.wanted = asyncio.Event()  #: Somebody waits in line, so a copy should start.
        self.began: str | None = None  #: When the copy that comes began to start.
        self.live: dict[str, Callable[[], None]] = {}
        self._opened: set[str] = set()
        self._grants: dict[str, tuple[float, str]] = {}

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
            name = secrets.token_hex(16)
            self._grants[token] = (time.monotonic() + 60, name)
            data = {"token": token, "expires_at": "soon", "max_duration_s": json.loads(body)["max_duration_s"]}
            return 201, {**data, "session_id": name} if self.names else data
        if head.method == "GET" and head.path == f"/v1/orgs/{ORG}/apps/{APP}" and may("list"):
            return 200, self._app()
        if head.method == "GET" and (one := _ONE.fullmatch(head.path)) and may("list"):
            return (200, {"id": one[1], "started_at": "then"}) if one[1] in self._opened else (404, {})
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

    def _app(self) -> dict[str, object]:
        """The state of the app, as the control plane shows it."""
        newest = self._newest()
        taken = sum(len(copy.sessions) for copy in newest)
        coming = {"revision_id": "new", "phase": "booting", "start": {"started_at": self.began, "phases": []}}
        return {
            "admission_mode": "paused" if self.paused else "open",
            "open_sessions": len(self.live),
            "ready_replicas": len(newest),
            "available_slots": len(newest) * self.places - taken,
            "spec_summary": {"min_warm": 0, "max_replicas": self.most},
            "runtime": {
                "revisions": [{"revision_id": "new", "active": True, **({"start_failed": {}} if self.failed else {})}],
                "allocations": [coming] if self.began else [],
                **({"placement_blocked": {"revision_id": "new", "last_seen": self.blocked}} if self.blocked else {}),
            },
        }

    def _newest(self) -> list[Copy]:
        newest = max((copy.revision for copy in self.copies), default=0)
        return [copy for copy in self.copies if copy.revision == newest]

    async def _session(self, head: heads.Head, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        until, name = self._grants.pop(head.bearer or "", (0.0, ""))
        if until < time.monotonic():
            writer.write(b"HTTP/1.1 401 X\r\ncontent-length: 0\r\n\r\n")
            return
        patience = time.monotonic() + int((head.all("sema-max-wait-ms") or ("0",))[0]) / 1000
        while not (fitting := [c for c in self._newest() if len(c.sessions) < self.places]):
            if time.monotonic() >= patience:
                break
            self.wanted.set()
            await asyncio.sleep(0.02)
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
            self._opened.add(name)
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
