"""Settings from the environment. Keys are read here and nowhere else, and are never printed."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit


class BadSettings(ValueError):
    """A setting is missing or wrong."""


#: Shorter ones can be guessed. ``openssl rand -hex 32`` gives 64 characters.
TOKEN_CHARS = 24
#: These stay the same in a header, in the app, in ``.env`` files and in the door's own settings. Base64 does
#: not: the app takes no ``/`` or ``=``, because the semafore client wants one word of RFC 9110.
#: Of one server, unless the operator says otherwise. A single GPU answers far fewer people at once.
MOST_SESSIONS = 50
_TOKEN = re.compile(rf"[A-Za-z0-9._~-]{{{TOKEN_CHARS},}}")


@dataclass(frozen=True)
class Door:
    """Who may connect."""

    token: str | None = field(default=None, repr=False)
    allow_everyone: bool = False
    #: How many may be open at once. Each one keeps pictures in memory and asks the model.
    most_sessions: int = MOST_SESSIONS

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Door:
        """Reads ``MAXIMUS_TOKEN``, ``MAXIMUS_ALLOW_EVERYONE`` and ``MAXIMUS_MOST_SESSIONS``."""
        token = env.get("MAXIMUS_TOKEN", "").strip() or None
        everyone = env.get("MAXIMUS_ALLOW_EVERYONE", "").strip().lower()
        if token is not None and _TOKEN.fullmatch(token) is None:
            raise BadSettings(
                f"MAXIMUS_TOKEN needs at least {TOKEN_CHARS} characters. Only letters, digits and - . _ ~ "
                "work everywhere. This makes a good one: openssl rand -hex 32"
            )
        if everyone not in ("", "yes"):
            raise BadSettings("MAXIMUS_ALLOW_EVERYONE can only be yes, or not set")
        if token is not None and everyone:
            raise BadSettings("set MAXIMUS_TOKEN or MAXIMUS_ALLOW_EVERYONE, not both")
        most = env.get("MAXIMUS_MOST_SESSIONS", "").strip() or str(MOST_SESSIONS)
        if not re.fullmatch(r"[1-9][0-9]{0,4}", most):
            raise BadSettings("MAXIMUS_MOST_SESSIONS must be a whole number from 1 to 99999")
        return cls(token, bool(everyone), int(most))


@dataclass(frozen=True)
class Settings:
    """Where the models are."""

    model: str
    model_url: str
    model_key: str | None = field(default=None, repr=False)
    check_model: str | None = None
    check_model_url: str | None = None
    check_model_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        """Reads ``MAXIMUS_*``. The check model is the action model unless it is set."""

        def get(name: str) -> str | None:
            return env.get(name, "").strip() or None

        model, url = get("MAXIMUS_MODEL"), get("MAXIMUS_MODEL_URL")
        if model is None or url is None:
            raise BadSettings("set MAXIMUS_MODEL and MAXIMUS_MODEL_URL, or start with --demo")
        check, check_url = get("MAXIMUS_CHECK_MODEL"), get("MAXIMUS_CHECK_MODEL_URL")
        for found in filter(None, (url, check_url)):
            if not found.startswith(("http://", "https://")):
                raise BadSettings("a model address must start with http:// or https://")
        if check_url and not check:
            raise BadSettings("MAXIMUS_CHECK_MODEL_URL needs MAXIMUS_CHECK_MODEL")
        return cls(
            model,
            url,
            get("MAXIMUS_MODEL_KEY"),
            check,
            check_url or (url if check else None),
            get("MAXIMUS_CHECK_MODEL_KEY") or (get("MAXIMUS_MODEL_KEY") if not check_url else None),
        )


@dataclass(frozen=True)
class SpeechSettings:
    """Where the speech recogniser is that the operator runs."""

    url: str
    model: str | None = None
    key: str | None = field(default=None, repr=False)
    provider: str = "vllm"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SpeechSettings | None:
        """Reads ``MAXIMUS_SPEECH_*``. ``None`` if there is no recogniser."""
        url, model, key, provider = (
            env.get(f"MAXIMUS_SPEECH_{name}", "").strip() or None
            for name in ("URL", "MODEL", "KEY", "PROVIDER")
        )
        if url is None:
            if model or key or provider:
                raise BadSettings("the other MAXIMUS_SPEECH_ settings need MAXIMUS_SPEECH_URL")
            return None
        _check_speech_address(url)
        if key is not None and not (key.isascii() and key.isprintable()):
            raise BadSettings("MAXIMUS_SPEECH_KEY has characters that no key has")
        return cls(url, model, key, provider or cls.provider)

    @property
    def is_open_to_others(self) -> bool:
        """Whether the voice and the key go to another machine without encryption."""
        parts = urlsplit(self.url)
        return parts.scheme in ("http", "ws") and not is_only_here(parts.hostname or "")


def is_only_here(host: str) -> bool:
    """Whether only programs on this computer can reach this address."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # a name can stand for any address


def _check_speech_address(url: str) -> None:
    try:
        parts = urlsplit(url)
        usable = parts.scheme in ("http", "https", "ws", "wss") and parts.hostname and parts.port != 0
    except ValueError:  # such as a port that is no number
        usable = False
    if not usable:
        raise BadSettings("MAXIMUS_SPEECH_URL must be an address that starts with http:// or https://")
    if re.search(r"[?#@\s]", url):
        raise BadSettings(
            "MAXIMUS_SPEECH_URL is only an address. A name, a password or a key does not belong in it. "
            "MAXIMUS_SPEECH_KEY is for the key"
        )
