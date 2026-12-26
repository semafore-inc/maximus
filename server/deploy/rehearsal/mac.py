"""The part of the Mac app that signs in and asks for sessions. The real one keeps its key in the Secure Enclave."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from base64 import urlsafe_b64encode
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from maximus_signin.proofs import Key


class Refusal(Exception):
    """The service said no. ``code`` says why."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"{status} {code}")
        self.status, self.code = status, code


class Mac:
    """One device. ``service`` is the address of the sign-in service: all that the app is shipped with."""

    def __init__(
        self,
        service: str,
        http: httpx.AsyncClient,
        clock: Callable[[], float] = time.time,
        address: str = "203.0.113.1",
    ) -> None:
        self._address = address  # a proxy would write it into this header
        self._clock = clock
        self.service = service
        self.http = http
        self.private = ec.generate_private_key(ec.SECP256R1())
        jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(self.private.public_key()))
        self.key = Key(jwk["x"], jwk["y"])

    def proof(self, act: str, **changes: object) -> str:
        """Signs one request."""
        now = int(self._clock())
        claims = {"aud": self.service, "iat": now, "exp": now + 60, "jti": secrets.token_urlsafe(16), "act": act}
        return jwt.encode({**claims, **changes}, self.private, algorithm="ES256", headers={"kid": self.key.device})

    async def ask(self, method: str, path: str, body: object = None, proof: str | None = None) -> dict[str, Any]:
        """A signed request."""
        headers = {"Authorization": f"Bearer {proof or self.proof(f'{method} {path}')}"}
        headers["X-Forwarded-For"] = self._address
        answer = await self.http.request(method, self.service + path, json=body, headers=headers)
        found = answer.json()
        if not found["ok"]:
            raise Refusal(answer.status_code, found["error"])
        data: dict[str, Any] = found["data"]
        return data

    async def browser(self, email: str) -> dict[str, str]:
        """What happens in the browser. Returns what the app then sends to the service."""
        about = (await self.http.get(f"{self.service}/v1/sign-in")).json()["data"]
        verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(16)
        challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        query = {"response_type": "code", "client_id": about["client_id"], "redirect_uri": about["redirect_uri"]}
        query |= {"scope": about["scope"], "state": state, "nonce": self.key.device, "login_hint": email}
        query |= {"code_challenge": challenge, "code_challenge_method": "S256"}
        back = await self.http.get(f"{about['authorize']}?{urlencode(query)}", follow_redirects=False)
        found = parse_qs(urlsplit(back.headers["location"]).query)
        if found["state"] != [state]:
            raise ValueError("the browser came back from another sign-in")
        return {"code": found["code"][0], "verifier": verifier}

    async def sign_in(self, email: str) -> dict[str, Any]:
        """The whole sign-in."""
        return await self.ask("POST", "/v1/devices", {**await self.browser(email), "key": self.key.jwk})
