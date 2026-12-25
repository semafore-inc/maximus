"""Settings of the sign-in service. Secrets are files, so that they appear in no list of processes or settings."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path

from .keeper import Limits
from .platforms import OwnServer, Platform, Semafore
from .provider import Provider, is_safe
from .service import Service
from .store import Store


class BadSettings(ValueError):
    """A setting is missing or wrong. The text never holds its value."""


def _need(env: Mapping[str, str], name: str) -> str:
    if not (text := env.get(name, "").strip()):
        raise BadSettings(f"set {name}")
    return text


def _address(env: Mapping[str, str], name: str) -> str:
    text = _need(env, name)
    if not is_safe(text.replace("wss://", "https://").replace("ws://", "http://")):
        raise BadSettings(f"{name} must be an encrypted address")
    return text


def _secret(env: Mapping[str, str], name: str) -> str | None:
    if not (file := env.get(name, "").strip()):
        return None
    try:
        return Path(file).read_text("utf-8").strip()
    except (OSError, ValueError):
        raise BadSettings(f"the file of {name} cannot be read") from None


def _limits(env: Mapping[str, str]) -> Limits:
    def number(name: str, default: float, low: float, high: float, *, can_be_off: bool = False) -> float:
        text = env.get(name, "").strip().lower()
        if can_be_off and text == "off":
            return math.inf
        try:
            found = float(text) if text else default
        except ValueError:
            found = math.nan
        if not low <= found <= high:
            raise BadSettings(f"{name} must be a number from {low:g} to {high:g}{', or off' if can_be_off else ''}")
        return found

    def count(name: str, default: float, high: int) -> float:
        found = number(name, default, 1, high, can_be_off=True)
        return found if math.isinf(found) else int(found)

    def minutes(name: str, default: float) -> float:
        return number(name, default, 1, 1440, can_be_off=True)

    least = Limits()
    return Limits(
        sessions=int(number("MAXIMUS_LIMIT_SESSIONS", least.sessions, 1, 20)),
        devices=int(number("MAXIMUS_LIMIT_DEVICES", least.devices, 1, 50)),
        days=number("MAXIMUS_LIMIT_DAYS", least.days, 1, 365),
        minutes_a_day=minutes("MAXIMUS_LIMIT_MINUTES_A_DAY", least.minutes_a_day),
        connected_minutes_a_day=minutes("MAXIMUS_LIMIT_CONNECTED_MINUTES_A_DAY", least.connected_minutes_a_day),
        seconds=int(number("MAXIMUS_LIMIT_SESSION_SECONDS", least.seconds, 60, 86400)),
        starts_a_day=count("MAXIMUS_LIMIT_STARTS_A_DAY", least.starts_a_day, 1000),
        start=number("MAXIMUS_START_MINUTES", least.start / 60, 0.1, 120) * 60,
    )


def folder(env: Mapping[str, str]) -> Path:
    """Where the store is."""
    return Path(env.get("MAXIMUS_SIGNIN_DATA", "").strip() or "/data")


def _platform(env: Mapping[str, str]) -> Platform:
    kind = _need(env, "MAXIMUS_SIGNIN_PLATFORM")
    if kind == "semafore":
        return Semafore(
            _address(env, "SEMAFORE_API"),
            _address(env, "SEMAFORE_GATEWAY"),
            _need(env, "SEMAFORE_ORG"),
            _need(env, "SEMAFORE_APP"),
            Path(_need(env, "SEMAFORE_KEYS")),
        )
    if kind == "own":
        key = _secret(env, "MAXIMUS_GRANT_PRIVATE_FILE")
        if key is None:
            raise BadSettings("set MAXIMUS_GRANT_PRIVATE_FILE")
        return OwnServer(_address(env, "MAXIMUS_SERVER_URL"), key)
    raise BadSettings("MAXIMUS_SIGNIN_PLATFORM must be semafore or own")


def service_from(env: Mapping[str, str]) -> Service:
    """The service for these settings."""
    allow = frozenset(rule.strip().lower() for rule in _need(env, "MAXIMUS_SIGNIN_ALLOW").split(",") if rule.strip())
    if any(rule != "anyone" and "@" not in rule for rule in allow):
        raise BadSettings("MAXIMUS_SIGNIN_ALLOW takes addresses, @domains, or anyone")
    provider = Provider(
        _address(env, "OIDC_ISSUER"),
        _need(env, "OIDC_CLIENT_ID"),
        _need(env, "OIDC_REDIRECT_URI"),
        client_secret=_secret(env, "OIDC_CLIENT_SECRET_FILE"),
    )
    limits, platform, url = _limits(env), _platform(env), _address(env, "MAXIMUS_SIGNIN_URL")
    return Service(url, Store(folder(env)), provider, platform, allow=allow, limits=limits)
