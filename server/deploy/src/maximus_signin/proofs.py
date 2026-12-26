"""Requests that a device signs with a key that never leaves it.

The app makes the key itself, in the Secure Enclave where there is one. So the app holds no secret when it is
downloaded, there is nothing to steal from the network, and to take a device away it is enough to forget its key.
"""

from __future__ import annotations

import hashlib
import json
import re
from base64 import urlsafe_b64encode
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import jwt

from .errors import No

#: How long a signature may be valid at most, and how far the clock of a Mac may be off.
MAX_LIFE = 120
CLOCK = 60
_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
_COORDINATE = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class Key:
    """The public half of a device's key, on the curve P-256."""

    x: str
    y: str

    @classmethod
    def read(cls, given: object) -> Key:
        """Reads a JWK. Anything but the four fields that are needed is refused."""
        if not isinstance(given, dict) or set(given) != {"kty", "crv", "x", "y"}:
            raise No(400, "bad_key")
        x, y = given["x"], given["y"]
        if (given["kty"], given["crv"]) != ("EC", "P-256") or not isinstance(x, str) or not isinstance(y, str):
            raise No(400, "bad_key")
        if not _COORDINATE.fullmatch(x) or not _COORDINATE.fullmatch(y):
            raise No(400, "bad_key")
        return cls(x, y)

    @property
    def jwk(self) -> dict[str, str]:
        """The key as it is stored."""
        return {"kty": "EC", "crv": "P-256", "x": self.x, "y": self.y}

    @property
    def device(self) -> str:
        """The name of the device: the thumbprint of its key (RFC 7638)."""
        text = json.dumps(dict(sorted(self.jwk.items())), separators=(",", ":"))
        return urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b"=").decode()


@dataclass(frozen=True)
class Proof:
    """A checked signature. ``name`` may be used once, until ``until``."""

    name: str
    until: float


def device_of(credential: str) -> str:
    """Which device a signature claims to be from. Nothing is checked yet."""
    try:
        device = jwt.get_unverified_header(credential).get("kid")
    except jwt.InvalidTokenError:
        raise No(401, "bad_proof") from None
    if not isinstance(device, str) or not _ID.fullmatch(device):
        raise No(401, "bad_proof")
    return device


def check(credential: str, key: Key, *, audience: str, act: str, now: float) -> Proof:
    """Checks that ``key`` has signed exactly this request, just now."""
    try:
        claims: Mapping[str, Any] = jwt.decode(
            credential,
            jwt.PyJWK({**key.jwk, "alg": "ES256"}),
            algorithms=["ES256"],
            audience=audience,
            options={"require": ["exp", "iat", "jti", "aud"], "verify_exp": False, "verify_iat": False},
        )
    except (jwt.PyJWTError, ValueError):  # also for a point that is not on the curve
        raise No(401, "bad_proof") from None
    issued, until, name = claims["iat"], claims["exp"], claims["jti"]
    if type(issued) is not int or type(until) is not int or not isinstance(name, str) or not _ID.fullmatch(name):
        raise No(401, "bad_proof")
    if claims.get("act") != act or not 0 < until - issued <= MAX_LIFE:
        raise No(401, "bad_proof")
    if issued > now + CLOCK or until <= now - CLOCK:
        raise No(401, "wrong_time")
    return Proof(name, until + CLOCK)
