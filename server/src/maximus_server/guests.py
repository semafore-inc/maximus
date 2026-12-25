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
from collections.abc import AsyncGenerator, Callable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

#: The runtime's first message is far smaller.
WELCOME_BYTES = 64 * 1024
_TEXT = 0x81  # a whole text message, not packed
_CONTROL = frozenset({0x89, 0x8A})  # ping and pong


def _nothing() -> None:
    """For a door that ends sessions in its own way."""


@dataclass(frozen=True)
class _Guest:
    address: str
    on_trial: bool  #: There is no place for it, unless it takes that of its own old session.
    send_away: Callable[[], None]


class Guests:
    """The sessions that may be served. Everybody, as long as there is no door."""

    def __init__(self) -> None:
        self._door = False
        self._names: Mapping[str, _Guest] = MappingProxyType({})

    def only_through_the_door(self) -> None:
        """From now on, only those who were let in count."""
        self._door = True

    def invite(
        self, address: str = "", *, on_trial: bool = False, send_away: Callable[[], None] = _nothing
    ) -> str:
        """A name for one new session, which only the door knows. ``send_away`` ends its connection."""
        name = f"door_{secrets.token_urlsafe(32)}"
        self._names = {**self._names, name: _Guest(address, on_trial, send_away)}
        return name

    def left(self, name: str) -> None:
        """The connection of this session is closed."""
        self._names = {key: guest for key, guest in self._names.items() if key != name}

    def addresses(self, *, on_trial: bool = False) -> list[str]:
        """Where the sessions come from that have a place, or those that still have none."""
        return [guest.address for guest in self._names.values() if guest.on_trial == on_trial]

    def may_stay(self, name: str, *, instead_of: str | None) -> bool:
        """Asked at its first message. ``instead_of`` is its own old session, if that is still open.

        The old one is sent away. A device whose network went away would otherwise count twice.
        """
        guest = self._names.get(name)
        if guest is None:
            return not self._door
        old = self._names.get(instead_of) if instead_of is not None else None
        if old is None or instead_of is None:
            if guest.on_trial:
                guest.send_away()
            return not guest.on_trial
        self.left(instead_of)
        self._names = {**self._names, name: replace(guest, on_trial=False)}
        old.send_away()
        return True

    def has_place(self, name: str) -> bool:
        """Whether this session is served, and not only waits to show that it continues another one."""
        guest = self._names.get(name)
        return not self._door if guest is None else not guest.on_trial

    def time_is_up(self, name: str) -> None:
        """Whoever has no place by now has to go."""
        guest = self._names.get(name)
        if guest is not None and guest.on_trial:
            guest.send_away()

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
