"""The little of WebSocket (RFC 6455) that the comparison needs, for a server on this computer.

The pinned packages have no WebSocket library, and a comparison should not add one to everybody's lock file.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from contextlib import suppress
from typing import Any
from urllib.parse import urlsplit

_MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10
LARGEST = 16 * 1024 * 1024


class Closed(ConnectionError):
    """The other side is gone, or does not speak WebSocket."""


def accept_key(key: str) -> str:
    """What a server answers to a client's key."""
    return base64.b64encode(hashlib.sha1(key.encode() + _MAGIC).digest()).decode()  # noqa: S324


def frame(kind: int, data: bytes, *, masked: bool) -> bytes:
    """One whole frame. Clients have to mask theirs."""
    size, flag = len(data), 0x80 if masked else 0
    if size < 126:
        head = bytes([0x80 | kind, flag | size])
    elif size < 65536:
        head = bytes([0x80 | kind, flag | 126]) + size.to_bytes(2, "big")
    else:
        head = bytes([0x80 | kind, flag | 127]) + size.to_bytes(8, "big")
    if not masked:
        return head + data
    mask = os.urandom(4)
    return head + mask + _masked(data, mask)


def _masked(data: bytes, mask: bytes) -> bytes:
    size = len(data)
    pattern = (mask * (size // 4 + 1))[:size]
    return (int.from_bytes(data, "big") ^ int.from_bytes(pattern, "big")).to_bytes(size, "big")


class Socket:
    """An open connection. ``client`` says which side this is."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, client: bool) -> None:
        self._reader, self._writer, self._client = reader, writer, client

    async def send(self, data: bytes | str) -> None:
        """Text for ``str``, binary for ``bytes``."""
        kind = TEXT if isinstance(data, str) else BINARY
        await self._send(kind, data.encode() if isinstance(data, str) else data)

    async def send_json(self, **message: Any) -> None:
        """One message as JSON text."""
        await self.send(json.dumps(message))

    async def _send(self, kind: int, data: bytes) -> None:
        try:
            self._writer.write(frame(kind, data, masked=self._client))
            await self._writer.drain()
        except (OSError, RuntimeError) as error:
            raise Closed(type(error).__name__) from None

    async def receive(self) -> bytes | str:
        """The next message. Raises :class:`Closed` when there will be none."""
        whole, first = b"", 0
        while True:
            last, kind, data = await self._frame()
            if kind == PING:
                await self._send(PONG, data)
            elif kind == CLOSE:
                raise Closed("closed by the other side")
            elif kind != PONG:
                first = first or kind
                whole += data
                if len(whole) > LARGEST:
                    raise Closed("message too large")
                if last:
                    return whole.decode("utf-8", "replace") if first == TEXT else whole

    async def _frame(self) -> tuple[bool, int, bytes]:
        try:
            one, two = await self._reader.readexactly(2)
            size = two & 0x7F
            if size >= 126:
                size = int.from_bytes(await self._reader.readexactly(2 if size == 126 else 8), "big")
            if size > LARGEST:
                raise Closed("frame too large")
            mask = await self._reader.readexactly(4) if two & 0x80 else b""
            data = await self._reader.readexactly(size)
        except (OSError, asyncio.IncompleteReadError) as error:
            raise Closed(type(error).__name__) from None
        return bool(one & 0x80), one & 0x0F, _masked(data, mask) if mask and data else data

    async def close(self) -> None:
        """Says goodbye and closes."""
        with suppress(Closed):
            await self._send(CLOSE, (1000).to_bytes(2, "big"))
        self._writer.close()


async def connect(url: str, *, key: str | None = None, patience: float = 10.0) -> Socket:
    """Opens a connection to a ``ws://`` address."""
    where = urlsplit(url)
    if where.scheme != "ws" or where.hostname is None:
        raise ValueError("the address must start with ws://")
    host, port = where.hostname, where.port or 80
    nonce = base64.b64encode(os.urandom(16)).decode()
    lines = [
        f"GET {where.path or '/'} HTTP/1.1", f"Host: {host}:{port}", "Upgrade: websocket",
        "Connection: Upgrade", f"Sec-WebSocket-Key: {nonce}", "Sec-WebSocket-Version: 13",
        *([f"Authorization: Bearer {key}"] if key else []),
    ]  # fmt: skip
    try:
        async with asyncio.timeout(patience):
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
    except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
        raise Closed(f"no connection: {type(error).__name__}") from None
    if " 101 " not in head.split("\r\n")[0] + " " or accept_key(nonce) not in head:
        writer.close()
        raise Closed(f"no WebSocket there: {head.splitlines()[0][:80]}")
    return Socket(reader, writer, client=True)
