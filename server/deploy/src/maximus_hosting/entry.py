"""Who may open a session. There are three ways, and a server uses one of them.

| Way | Who has checked the person | What the connection brings |
|---|---|---|
| ``semafore`` | Semafore's gateway, which has used up a grant | The gateway's name for the session |
| ``grants`` | Our sign-in service, on a server of your own | A grant that the service has signed |
| ``token`` | Nobody. The server belongs to one person | ``MAXIMUS_TOKEN`` |
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from .heads import SESSION_HEADER, Head

#: For whom a signature counts. A grant opens no control request, and the other way round.
SESSION_AUDIENCE = "maximus-session"
CONTROL_AUDIENCE = "maximus-control"
ALGORITHM = "EdDSA"
#: How long a signature may be valid at most, whatever it says itself.
MAX_LIFE = 60
MAX_SESSION = 24 * 3600
#: How many used signatures are remembered. They are forgotten when they expire.
MAX_USED = 100_000

_NAME = re.compile(r"[A-Za-z0-9_-]{16,128}")


class Refused(Exception):
    """This connection opens no session. The reason is safe to log."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class Guest:
    """A connection that may open a session."""

    session: str | None = None  #: Its name, given by whoever checked the person.
    seconds: float | None = None  #: How long it may last. ``None`` if somebody else ends it.


class Entry(Protocol):
    """Decides about each connection."""

    shared: bool  #: Whether people who do not know each other use this server.
    behind_gateway: bool  #: Whether only a platform's own gateway can reach the port.

    def admit(self, head: Head) -> Guest:
        """Lets a connection in, or raises :class:`Refused`."""
        ...


class SemaforeEntry:
    """Behind Semafore's gateway. It has used up the grant, and removed every such header of the client."""

    shared = True
    behind_gateway = True

    def admit(self, head: Head) -> Guest:
        """See :class:`Entry`."""
        names = head.all(SESSION_HEADER)
        if len(names) != 1 or not _NAME.fullmatch(names[0]):
            raise Refused(403, "it did not come through the gateway")
        return Guest(names[0])


class TokenEntry:
    """A server for one person, who knows its token."""

    shared = False
    behind_gateway = False

    def __init__(self, token: str) -> None:
        self._expected = _digest(token)

    def admit(self, head: Head) -> Guest:
        """See :class:`Entry`."""
        if not hmac.compare_digest(_digest(head.bearer or ""), self._expected):
            raise Refused(401, "it did not bring the right token")
        return Guest()


class GrantEntry:
    """Grants from our own sign-in service. This side holds only the public key."""

    shared = True
    behind_gateway = False

    def __init__(self, public_key: str, clock: Callable[[], float] = time.time) -> None:
        self._key = read_public_key(public_key)
        self._clock = clock
        self._started = int(clock())
        self._used: Mapping[str, float] = {}

    def admit(self, head: Head) -> Guest:
        """See :class:`Entry`."""
        claims = self._read(head.bearer, SESSION_AUDIENCE)
        name, seconds = claims["jti"], claims.get("seconds")
        if type(seconds) is not int or not 1 <= seconds <= MAX_SESSION:
            raise Refused(401, "its grant names no valid length")
        return Guest(name, seconds)

    def control(self, head: Head) -> None:
        """Lets the sign-in service ask about sessions, or end one. Signed for this one request."""
        if self._read(head.bearer, CONTROL_AUDIENCE).get("act") != f"{head.method} {head.target}":
            raise Refused(401, "it was signed for another request")

    def _read(self, credential: str | None, audience: str) -> dict[str, Any]:
        if credential is None:
            raise Refused(401, "it brought no grant")
        try:
            claims: dict[str, Any] = jwt.decode(
                credential,
                self._key,
                algorithms=[ALGORITHM],
                audience=audience,
                options={"require": ["exp", "iat", "jti", "aud"], "verify_exp": False, "verify_iat": False},
            )
        except jwt.InvalidTokenError as error:
            raise Refused(401, f"its grant is not valid: {type(error).__name__}") from None
        self._once(claims)
        return claims

    def _once(self, claims: Mapping[str, Any]) -> None:
        now, issued, until, name = self._clock(), claims["iat"], claims["exp"], claims["jti"]
        if type(issued) is not int or type(until) is not int or not isinstance(name, str):
            raise Refused(401, "its grant is not well formed")
        if not _NAME.fullmatch(name) or not 0 < until - issued <= MAX_LIFE:
            raise Refused(401, "its grant is not well formed")
        # One from before this server started may have been used on the server before it.
        if not self._started <= issued <= now + 5 or until <= now:
            raise Refused(401, "its grant is from another time")
        self._used = {used: end for used, end in self._used.items() if end > now}
        if name in self._used or len(self._used) >= MAX_USED:
            raise Refused(401, "its grant was used before")
        self._used = {**self._used, name: until}


def read_public_key(text: str) -> Ed25519PublicKey:
    """The key as an object. Raises ``ValueError`` for any other kind."""
    try:
        key = load_pem_public_key(text.encode())
    except UnsupportedAlgorithm:
        raise ValueError("not an Ed25519 key") from None
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("not an Ed25519 key")
    return key


def _digest(text: str) -> bytes:
    # Digests have one length, so the time says nothing about the token or how long it is.
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).digest()
