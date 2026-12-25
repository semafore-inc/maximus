"""Which sessions came in through the door.

The runtime behind the door listens on a port of this computer, so another program here could connect to it
without the token. It does not tell the agent who connected or with which headers. But whoever connects can
name the session. So the door gives each one a long random name, which nobody can guess and no log shows, and
the agent answers only sessions with such a name. The runtime's first message says whether it took the name.
If somebody learns one all the same, their session is still another one than the first with that name: see
:class:`~maximus_server.app.Connections`.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import AsyncGenerator, Callable

#: The runtime's first message is far smaller.
WELCOME_BYTES = 64 * 1024
_TEXT = 0x81  # a whole text message, not packed
_CONTROL = frozenset({0x89, 0x8A})  # ping and pong


class Guests:
    """The sessions that may be served. Everybody, as long as there is no door."""

    def __init__(self) -> None:
        self._door = False
        self._names: frozenset[str] = frozenset()

    def only_through_the_door(self) -> None:
        """From now on, only those who were let in count."""
        self._door = True

    def invite(self) -> str:
        """A name for one new session, which only the door knows."""
        name = f"door_{secrets.token_urlsafe(32)}"
        self._names = self._names | {name}
        return name

    def left(self, name: str) -> None:
        """The connection of this session is closed."""
        self._names = self._names - {name}

    def knows(self, name: str) -> bool:
        """Whether this session may be served."""
        return not self._door or name in self._names


async def answer_of(
    reader: asyncio.StreamReader, found: Callable[[str], None]
) -> AsyncGenerator[bytes, None]:
    """The runtime's answer up to its first message, in pieces to pass on at once.

    ``found`` gets the session's name, before the message that tells it to the device. Without a name it is
    not called. The pieces still have to be passed on, but the session is not served.
    """
    try:
        head = await reader.readuntil(b"\r\n\r\n")
        yield head
        opened = head.split(b" ")[1:2] == [b"101"]
        while opened:
            start = await reader.readexactly(2)
            first, size = start
            if size in (126, 127):
                longer = await _part(reader, 2 if size == 126 else 8, start)
                size = int.from_bytes(longer, "big")
                start += longer
            if size > WELCOME_BYTES or first not in _CONTROL | {_TEXT}:
                yield start
                return
            message = await _part(reader, size, start)
            if first == _TEXT:
                opened = False
                if (name := _name(message)) is not None:
                    found(name)
            yield start + message
    except asyncio.IncompleteReadError as short:
        yield short.partial
    except asyncio.LimitOverrunError:
        return  # nothing was taken out


async def _part(reader: asyncio.StreamReader, size: int, before: bytes) -> bytes:
    """The next bytes. If they do not come, the error holds those from before too."""
    try:
        return await reader.readexactly(size)
    except asyncio.IncompleteReadError as short:
        raise asyncio.IncompleteReadError(before + short.partial, size) from short


def _name(message: bytes) -> str | None:
    try:
        welcome = json.loads(message)
    except ValueError:
        return None
    if not isinstance(welcome, dict) or welcome.get("type") != "runtime.welcome":
        return None
    name = welcome.get("session_id")
    return name if isinstance(name, str) else None
