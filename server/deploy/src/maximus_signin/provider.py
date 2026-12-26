"""The identity provider: any that speaks OpenID Connect with PKCE."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from .errors import No, Unreachable

ALGORITHMS = ("RS256", "ES256")
#: Keys are asked for again after this long, and sooner for an unknown one, but not more often than that.
KEEP_KEYS = 3600.0
ASK_AGAIN = 30.0


@dataclass(frozen=True)
class Person:
    """Who signed in. Used to decide, and then forgotten: only digests are stored."""

    issuer: str
    subject: str
    email: str | None  #: Only if the provider has checked it.


class Provider:
    """Turns the code that a sign-in ends with into a person."""

    def __init__(
        self,
        issuer: str,
        client_id: str,
        redirect_uri: str,
        *,
        client_secret: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self._secret = client_secret
        self._clock = clock
        self._http = httpx.AsyncClient(transport=transport, timeout=10, trust_env=False)
        self._about: Mapping[str, Any] | None = None
        self._keys: jwt.PyJWKSet | None = None
        self._asked = float("-inf")
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        """Closes the connections."""
        await self._http.aclose()

    async def invitation(self) -> dict[str, str]:
        """What the app needs to open the browser. It adds ``state``, the challenge, and ``nonce``."""
        return {
            "authorize": await self._address("authorization_endpoint"),
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": "openid email",
        }

    async def person(self, code: str, verifier: str, *, nonce: str) -> Person:
        """Redeems the code. ``nonce`` binds the sign-in to the key of the device that began it."""
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
        }
        url = await self._address("token_endpoint")
        answer = await self._ask("POST", url, data=form | ({"client_secret": self._secret} if self._secret else {}))
        if answer.status_code in (400, 401, 403):
            raise No(401, "sign_in_failed")
        token = _object(answer).get("id_token")
        if not isinstance(token, str):
            raise Unreachable("the identity provider sent no id_token")
        claims = await self._claims(token)
        if claims.get("nonce") != nonce or claims.get("azp", self.client_id) != self.client_id:
            raise No(401, "sign_in_failed")
        email = claims.get("email")
        checked = isinstance(email, str) and claims.get("email_verified") is True
        return Person(self.issuer, str(claims["sub"]), str(email).strip().lower() if checked else None)

    async def _claims(self, token: str) -> Mapping[str, Any]:
        try:
            key = await self._key(jwt.get_unverified_header(token).get("kid"))
            claims: Mapping[str, Any] = jwt.decode(
                token,
                key,
                algorithms=list(ALGORITHMS),
                audience=self.client_id,
                issuer=self.issuer,
                leeway=60,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
        except jwt.InvalidTokenError:
            raise No(401, "sign_in_failed") from None
        return claims

    async def _key(self, name: object) -> jwt.PyJWK:
        async with self._lock:
            age = self._clock() - self._asked
            known = {key.key_id: key for key in self._keys.keys} if self._keys is not None else {}
            if age > KEEP_KEYS or (name not in known and age > ASK_AGAIN):
                answer = _object(await self._ask("GET", await self._address("jwks_uri")))
                try:
                    self._keys = jwt.PyJWKSet.from_dict(dict(answer))
                except (jwt.PyJWTError, KeyError, TypeError):
                    raise Unreachable("the keys of the identity provider cannot be read") from None
                self._asked = self._clock()
                known = {key.key_id: key for key in self._keys.keys}
        if not isinstance(name, str) or name not in known:
            raise No(401, "sign_in_failed")
        return known[name]

    async def _address(self, name: str) -> str:
        if self._about is None:
            url = self.issuer.rstrip("/") + "/.well-known/openid-configuration"
            about = _object(await self._ask("GET", url))
            if about.get("issuer") != self.issuer:
                raise Unreachable("the identity provider calls itself something else")
            self._about = about
        address = self._about.get(name)
        if not isinstance(address, str) or not is_safe(address):
            raise Unreachable(f"the identity provider has no usable {name}")
        return address

    async def _ask(self, method: str, url: str, **options: Any) -> httpx.Response:
        try:
            return await self._http.request(method, url, **options)
        except httpx.HTTPError as error:
            raise Unreachable(f"the identity provider did not answer: {type(error).__name__}") from None


def is_safe(url: str) -> bool:
    """Encrypted, or on this computer."""
    parts = httpx.URL(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.host in ("127.0.0.1", "localhost", "::1"))


def _object(answer: httpx.Response) -> Mapping[str, Any]:
    try:
        found = answer.json() if answer.status_code == 200 else None
    except ValueError:
        found = None
    if not isinstance(found, dict):
        raise Unreachable(f"the identity provider answered {answer.status_code}")
    return found
