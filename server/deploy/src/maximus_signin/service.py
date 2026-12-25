"""The interface for the app. ``SIGN_IN.md`` describes every request."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import proofs
from .errors import No, Unreachable
from .keeper import Keeper, Limits
from .platforms import Platform
from .proofs import Key
from .provider import Person, Provider
from .rates import Rate
from .store import Device, Store

log = logging.getLogger("maximus.signin")

BODY_BYTES = 8 * 1024
BODY_SECONDS = 10.0
#: Sign-ins of all people together, because each one asks the identity provider, and from one address.
SIGN_INS_A_MINUTE = 60
SIGN_INS_OF_ONE_ADDRESS = 10
#: Questions for a place, also those that get none, because the platform may have to be asked. An app asks 6 times.
ASKS_A_MINUTE = 6000
ASKS_OF_ONE_PERSON = 60
_CODE = re.compile(r"[\x21-\x7e]{1,2048}")
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
_SESSION = re.compile(r"[A-Za-z0-9_-]{16,128}")

Answer = Callable[["Service", Request], Awaitable[dict[str, Any]]]


def allowed(person: Person, rules: frozenset[str]) -> bool:
    """Whether a person with a checked address may use this server: by address, by ``@domain``, or as ``anyone``."""
    if person.email is None or person.email.count("@") != 1:
        return False  # not even for ``anyone``, because the operator could not shut this person out
    if "anyone" in rules:
        return True
    return person.email in rules or f"@{person.email.partition('@')[2]}" in rules


class Service:
    """All that the app can ask for."""

    def __init__(
        self,
        url: str,
        store: Store,
        provider: Provider,
        platform: Platform,
        *,
        allow: frozenset[str],
        limits: Limits,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._url = url.rstrip("/")
        self._store = store
        self._provider = provider
        self._platform = platform
        self._allow = allow
        self._limits = limits
        self._clock = clock
        self._sign_ins = Rate(SIGN_INS_OF_ONE_ADDRESS, SIGN_INS_A_MINUTE)
        self._asks = Rate(ASKS_OF_ONE_PERSON, ASKS_A_MINUTE)
        self.keeper = Keeper(store, platform, limits, clock)

    def app(self) -> Starlette:
        """The web application. It watches the sessions for as long as it runs."""
        routes = [
            Route("/health", _route(Service._health), methods=["GET"]),
            Route("/v1/sign-in", _route(Service._invitation), methods=["GET"]),
            Route("/v1/devices", _route(Service._sign_in), methods=["POST"]),
            Route("/v1/devices", _route(Service._devices), methods=["GET"]),
            Route("/v1/devices/{device}", _route(Service._forget_device), methods=["DELETE"]),
            Route("/v1/connect", _route(Service._connect), methods=["POST"]),
            Route("/v1/sessions", _route(Service._claim), methods=["POST"]),
            Route("/v1/me", _route(Service._forget_me), methods=["DELETE"]),
        ]
        app = Starlette(routes=routes, lifespan=self._life)
        app.state.service = self
        return app

    @asynccontextmanager
    async def _life(self, _app: Starlette) -> AsyncIterator[None]:
        watching = asyncio.create_task(self.keeper.run())
        try:
            yield
        finally:
            watching.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watching
            await self.keeper.close()
            await self._provider.close()
            await self._platform.close()

    async def _health(self, _request: Request) -> dict[str, Any]:
        return {}

    async def _invitation(self, _request: Request) -> dict[str, Any]:
        return {**await self._provider.invitation(), "code_challenge_method": "S256"}

    async def _sign_in(self, request: Request) -> dict[str, Any]:
        """The end of a sign-in: a code for a person, and the key of the device that they sit at."""
        if not self._sign_ins.allows(request.client.host if request.client else "", self._clock()):
            raise No(429, "too_fast")
        body = await _body(request, {"code", "verifier", "key"})
        key = Key.read(body["key"])
        self._prove(request, key)
        if not _matches(_CODE, body["code"]) or not _matches(_VERIFIER, body["verifier"]):
            raise No(400, "bad_request")
        # The sign-in names the key, so a code that somebody else got hold of adds no other device.
        person = await self._provider.person(body["code"], body["verifier"], nonce=key.device)
        if not allowed(person, self._allow):
            raise No(403, "not_invited")
        now, limits = self._clock(), self._limits
        if not self._store.sign_in(person, key, now=now, days=limits.days, most=limits.devices):
            raise No(403, "blocked")
        found = self._store.device(key.device)
        return {"device": key.device, "expires_at": int(found.expires) if found else None}

    async def _connect(self, request: Request) -> dict[str, Any]:
        device = self._who(request)
        if not self._asks.allows(device.person, self._clock()):
            raise No(429, "too_fast")
        grant = await self.keeper.grant(device)
        return {
            "url": grant.url,
            "grant": grant.token,
            "expires_at": grant.expires_at,
            "max_duration_s": self._limits.seconds,
            "session": grant.session,
        }

    async def _claim(self, request: Request) -> dict[str, Any]:
        device = self._who(request)
        session = (await _body(request, {"session"}))["session"]
        if not _matches(_SESSION, session):
            raise No(400, "bad_request")
        await self.keeper.claim(device, session)
        return {}

    async def _devices(self, request: Request) -> dict[str, Any]:
        me = self._who(request)
        return {
            "devices": [
                {"device": d.id, "this": d.id == me.id, "since": int(d.created), "used": int(d.used)}
                for d in self._store.devices(me.person)
            ]
        }

    async def _forget_device(self, request: Request) -> dict[str, Any]:
        me, name = self._who(request), request.path_params["device"]
        if not self._store.forget_device(name, me.person):
            raise No(404, "no_such_device")
        await self.keeper.end(s.id for s in self._store.sessions(self._clock()).values() if s.device == name)
        return {}

    async def _forget_me(self, request: Request) -> dict[str, Any]:
        me = self._who(request)
        self._store.forget_person(me.person)
        await self.keeper.end(s.id for s in self._store.sessions(self._clock()).values() if s.person == me.person)
        return {}

    def _who(self, request: Request) -> Device:
        """The device that has signed this request."""
        device = self._store.device(proofs.device_of(_credential(request)))
        if device is None:
            raise No(401, "sign_in_again")  # never signed in, taken out, or blocked
        self._prove(request, device.key)
        if device.blocked or device.expires <= self._clock():
            raise No(401, "sign_in_again")
        return device

    def _prove(self, request: Request, key: Key) -> None:
        act = f"{request.method} {request.url.path}"
        now = self._clock()
        proof = proofs.check(_credential(request), key, audience=self._url, act=act, now=now)
        if not self._store.use_proof(f"{key.device}.{proof.name}", proof.until, now):
            raise No(401, "used_before")


def _matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _credential(request: Request) -> str:
    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not credential:
        raise No(401, "bad_proof")
    return credential


async def _body(request: Request, fields: set[str]) -> dict[str, Any]:
    raw = b""
    try:
        async with asyncio.timeout(BODY_SECONDS):
            async for piece in request.stream():
                raw += piece
                if len(raw) > BODY_BYTES:
                    raise No(413, "too_large")
    except TimeoutError:
        raise No(400, "bad_request") from None
    try:
        found = json.loads(raw)
    except ValueError:
        raise No(400, "bad_request") from None
    if not isinstance(found, dict) or set(found) != fields:
        raise No(400, "bad_request")
    return found


def _route(answer: Answer) -> Callable[[Request], Awaitable[JSONResponse]]:
    async def respond(request: Request) -> JSONResponse:
        headers = {"cache-control": "no-store"}
        about = None
        try:
            data = await answer(request.app.state.service, request)
            return JSONResponse({"ok": True, "data": data, "error": None}, headers=headers)
        except No as no:
            status, code, about = no.status, no.code, no.data
            if about is not None and about.get("ask_again_s"):
                headers["retry-after"] = str(about["ask_again_s"])
        except Unreachable as error:
            log.warning("%s", error)
            status, code = 503, "try_again"
        return JSONResponse({"ok": False, "data": about, "error": code}, status, headers=headers)

    return respond
