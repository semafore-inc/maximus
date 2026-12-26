"""Settings from the environment. Keys are read here and nowhere else, and are never printed."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


class BadSettings(ValueError):
    """A setting is missing or wrong."""


#: Shorter ones can be guessed. ``openssl rand -hex 32`` gives 64 characters.
TOKEN_CHARS = 24
#: Of one server, and of one address, unless the operator says otherwise. A single GPU answers far fewer
#: people at once, and several of them can share an address.
MOST_SESSIONS, MOST_EACH = 50, 10
#: These stay the same in a header, in the app, in ``.env`` files and in the door's own settings. Base64 does
#: not: the app takes no ``/`` or ``=``, because the semafore client wants one word of RFC 9110.
_TOKEN = re.compile(rf"[A-Za-z0-9._~-]{{{TOKEN_CHARS},}}")


@dataclass(frozen=True)
class Door:
    """Who may connect."""

    token: str | None = field(default=None, repr=False)
    allow_everyone: bool = False
    #: How many may be open at once. Each one keeps pictures in memory and asks the model.
    most_sessions: int = MOST_SESSIONS
    most_each: int = MOST_EACH  #: The same for one address, so that nobody can take all of them.
    #: Whether something in front of this server writes the address of the device into ``X-Forwarded-For``.
    behind_proxy: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Door:
        """Reads ``MAXIMUS_TOKEN``, ``MAXIMUS_ALLOW_EVERYONE``, and how many may come from where."""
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
        proxy = env.get("MAXIMUS_BEHIND_PROXY", "").strip().lower() or "no"
        if proxy not in ("yes", "no"):
            raise BadSettings("MAXIMUS_BEHIND_PROXY can only be yes or no")
        most = _count(env, "MAXIMUS_MOST_SESSIONS", MOST_SESSIONS)
        each = _count(env, "MAXIMUS_MOST_SESSIONS_PER_ADDRESS", MOST_EACH)
        return cls(token, bool(everyone), most, each, proxy == "yes")


def _count(env: Mapping[str, str], name: str, usual: int) -> int:
    text = env.get(name, "").strip() or str(usual)
    if not re.fullmatch(r"[1-9][0-9]{0,4}", text):
        raise BadSettings(f"{name} must be a whole number from 1 to 99999")
    return int(text)


#: The longest watch that can be set, in minutes. Each one keeps a request open.
MOST_MINUTES = 24 * 60


@dataclass(frozen=True)
class Settings:
    """Where the models are."""

    model: str
    model_url: str
    model_key: str | None = field(default=None, repr=False)
    check_model: str | None = None
    check_model_url: str | None = None
    check_model_key: str | None = field(default=None, repr=False)
    model_file: Path | None = None  #: See :mod:`maximus_server.models.profile`.
    check_model_file: Path | None = None
    read_ahead: bool = False
    watch_minutes: int = 30  #: How long a request may wait for something on the screen. 0: not at all.

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        """Reads ``MAXIMUS_*``. The check model is the action model unless it is set."""

        def get(name: str) -> str | None:
            return env.get(name, "").strip() or None

        file, check_file = _file(get("MAXIMUS_MODEL_FILE")), _file(get("MAXIMUS_CHECK_MODEL_FILE"))
        model, url = get("MAXIMUS_MODEL") or (file.stem if file else None), get("MAXIMUS_MODEL_URL")
        if model is None or url is None:
            raise BadSettings(
                "set MAXIMUS_MODEL_URL and MAXIMUS_MODEL or MAXIMUS_MODEL_FILE, or start with --demo"
            )
        check = get("MAXIMUS_CHECK_MODEL") or (check_file.stem if check_file else None)
        check_url = get("MAXIMUS_CHECK_MODEL_URL")
        for found in filter(None, (url, check_url)):
            if not found.startswith(("http://", "https://")):
                raise BadSettings("a model address must start with http:// or https://")
        if check_url and not check:
            raise BadSettings("MAXIMUS_CHECK_MODEL_URL needs MAXIMUS_CHECK_MODEL")
        read_ahead = (get("MAXIMUS_READ_AHEAD") or "no").lower()
        if read_ahead not in ("yes", "no"):
            raise BadSettings("MAXIMUS_READ_AHEAD can only be yes or no")
        minutes = get("MAXIMUS_WATCH_MINUTES") or "30"
        if not (minutes.isascii() and minutes.isdigit() and int(minutes[:5]) <= MOST_MINUTES):
            raise BadSettings(f"MAXIMUS_WATCH_MINUTES must be a whole number from 0 to {MOST_MINUTES}")
        return cls(
            model,
            url,
            get("MAXIMUS_MODEL_KEY"),
            check,
            check_url or (url if check else None),
            get("MAXIMUS_CHECK_MODEL_KEY") or (get("MAXIMUS_MODEL_KEY") if not check_url else None),
            file,
            check_file,
            read_ahead == "yes",
            int(minutes),
        )


def _file(text: str | None) -> Path | None:
    """A model's file. Its name without ``.json`` is the name of the model, unless another one is set."""
    if text is None:
        return None
    if not text.endswith(".json"):
        raise BadSettings("a model's file must end in .json")
    return Path(text)


@dataclass(frozen=True)
class SpeechSettings:
    """Where the speech recogniser is that the operator runs."""

    url: str
    model: str | None = None
    key: str | None = field(default=None, repr=False)
    provider: str = "vllm"
    file: Path | None = None  #: Of the speech model. It names the provider instead.

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SpeechSettings | None:
        """Reads ``MAXIMUS_SPEECH_*``. ``None`` if there is no recogniser."""
        url, model, key, provider, named = (
            env.get(f"MAXIMUS_SPEECH_{name}", "").strip() or None
            for name in ("URL", "MODEL", "KEY", "PROVIDER", "FILE")
        )
        file = _file(named)
        if file and provider:
            raise BadSettings("set MAXIMUS_SPEECH_PROVIDER or MAXIMUS_SPEECH_FILE, not both")
        if url is None:
            if model or key or provider or file:
                raise BadSettings("the other MAXIMUS_SPEECH_ settings need MAXIMUS_SPEECH_URL")
            return None
        _check_speech_address(url)
        if key is not None and not (key.isascii() and key.isprintable()):
            raise BadSettings("MAXIMUS_SPEECH_KEY has characters that no key has")
        name = model or (file.stem if file else None)
        return cls(url, name, key, provider or cls.provider, file)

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
