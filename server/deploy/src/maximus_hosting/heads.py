"""Reads the first request of a connection, and writes the one that goes on to the runtime."""

from __future__ import annotations

import re
from dataclasses import dataclass

from maximus_server.door import NAME_HEADER

#: What a WebSocket needs. Everything else stays here: a header that names a session, for example, would let one
#: person enter the session of another.
_PASSED_ON = (
    "host",
    "sec-websocket-key",
    "sec-websocket-version",
    "sec-websocket-protocol",
    "sec-websocket-extensions",
)
SESSION_HEADER = "x-semafore-session"
_KEY = re.compile(r"[A-Za-z0-9+/]{22}==")


@dataclass(frozen=True)
class Head:
    """The first request of a connection."""

    method: str
    target: str
    headers: tuple[tuple[str, str], ...]

    @property
    def path(self) -> str:
        """The address without its query."""
        return self.target.partition("?")[0]

    def all(self, name: str) -> tuple[str, ...]:
        """Every value of a header."""
        return tuple(value for key, value in self.headers if key == name)

    @property
    def bearer(self) -> str | None:
        """The credential, if there is exactly one."""
        given = self.all("authorization")
        scheme, _, credential = given[0].partition(" ") if len(given) == 1 else ("", "", "")
        return credential.strip() or None if scheme.lower() == "bearer" else None

    @property
    def opens_a_socket(self) -> bool:
        """Whether this is a whole request for a WebSocket, and brings nothing that could hide a second request."""
        upgrade = tuple(value.lower() for value in self.all("upgrade"))
        body = self.all("content-length") + self.all("transfer-encoding")
        keys = self.all("sec-websocket-key")
        whole = len(keys) == 1 and _KEY.fullmatch(keys[0]) and self.all("sec-websocket-version") == ("13",)
        return self.method == "GET" and upgrade == ("websocket",) and bool(whole) and not body


def parse(raw: bytes) -> Head:
    """Reads a request up to its empty line. Raises ``ValueError`` for anything unusual."""
    first, *lines = raw.decode("latin-1").removesuffix("\r\n\r\n").split("\r\n")
    method, target, version = first.split(" ")
    if version != "HTTP/1.1" or not target.startswith("/"):
        raise ValueError("not a request for this server")
    pairs = [line.partition(":") for line in lines]
    if any(not colon or not name or name != name.strip() for name, colon, _ in pairs):
        raise ValueError("a header is not well formed")
    headers = tuple((name.lower(), value.strip()) for name, _, value in pairs)
    if any(character in value for _, value in headers for character in "\r\n\0"):
        raise ValueError("a header is not well formed")
    return Head(method, target, headers)


def passed_on(head: Head, path: str, session: str, *, header: str = NAME_HEADER) -> bytes:
    """The request for the runtime. Only what a WebSocket needs, and the name of the session in ``header``."""
    kept = [(name, value) for name, value in head.headers if name in _PASSED_ON]
    ours = [("connection", "Upgrade"), ("upgrade", "websocket")]
    named = [(header, session)]
    lines = [f"GET {path} HTTP/1.1", *(f"{name}: {value}" for name, value in (*kept, *ours, *named))]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
