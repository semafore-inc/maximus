"""Settings from the environment. Keys are read here and nowhere else, and are never printed."""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from .recognisers.beside import Beside


class BadSettings(ValueError):
    """A setting is missing or wrong."""


#: What ``MAXIMUS_SPEECH_SECOND`` can be: the first recogniser again, or a program like one of these servers.
SECOND_KINDS = ("same", "llama", "nemo")
#: semafore waits 5 s for the last text, and the first recogniser needs some of that.
MIN_PATIENCE_MS, MAX_PATIENCE_MS = 100, 3000
MOST_WORDS, LONGEST_WORD = 50, 60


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


#: Each hosted service that this server knows how to ask, and its address.
SERVICES: Mapping[str, str] = MappingProxyType({"openrouter": "https://openrouter.ai/api/v1"})
#: How much a model may think, as these services call it. The least first.
THINKING = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
MOST_USD = 1000.0


@dataclass(frozen=True)
class Hosted:
    """The model runs at a service that is paid for each question. The pictures of the screen go there."""

    service: str
    model: str | None = None  #: Its name there. This and the next two stand in the model's file otherwise.
    provider: str | None = None
    thinking: str | None = None
    usd_per_day: float = 5.0  #: For everybody who uses this server.
    usd_per_session: float = 2.0
    spent_file: Path | None = None  #: Without it, a new start of the server begins the day at zero.
    usd_in_all: float | None = None  #: For ever. It needs the file.
    key_needs_limit: bool = True  #: Without the file, the key needs a limit at the service that lasts.

    @property
    def providers(self) -> tuple[str, ...]:
        """The first choice first. None if the setting is missing."""
        return tuple(name.strip() for name in (self.provider or "").split(",") if name.strip())

    def host_of(self, url: str) -> str:
        """Where the pictures go, as the person is told: the host name in its address."""
        return urlsplit(url).hostname or self.service

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Hosted | None:
        """Reads ``MAXIMUS_MODEL_SERVICE`` and what belongs to it. ``None`` without a service."""
        service = env.get("MAXIMUS_MODEL_SERVICE", "").strip().lower()
        limits = ("USD_PER_DAY", "USD_PER_SESSION", "USD_IN_ALL", "KEY_LIMIT")
        names = ("PROVIDER", "THINKING", *limits, "SPENT_FILE")
        given = {name: env.get(f"MAXIMUS_MODEL_{name}", "").strip() for name in names}
        if not service:
            if lonely := [f"MAXIMUS_MODEL_{name}" for name, text in given.items() if text]:
                raise BadSettings(f"{lonely[0]} needs MAXIMUS_MODEL_SERVICE")
            return None
        if service not in SERVICES:
            raise BadSettings(f"MAXIMUS_MODEL_SERVICE can only be {' or '.join(SERVICES)}, or not set")
        if given["THINKING"] and given["THINKING"] not in THINKING:
            raise BadSettings(f"MAXIMUS_MODEL_THINKING must be one of: {', '.join(THINKING)}")
        if given["USD_IN_ALL"] and not given["SPENT_FILE"]:
            raise BadSettings("MAXIMUS_MODEL_USD_IN_ALL needs MAXIMUS_MODEL_SPENT_FILE to remember it")
        if given["KEY_LIMIT"] not in ("", "none"):
            raise BadSettings("MAXIMUS_MODEL_KEY_LIMIT can only be none, or not set")
        return cls(
            service,
            env.get("MAXIMUS_MODEL", "").strip() or None,
            given["PROVIDER"] or None,
            given["THINKING"] or None,
            _usd(given["USD_PER_DAY"], cls.usd_per_day, "MAXIMUS_MODEL_USD_PER_DAY"),
            _usd(given["USD_PER_SESSION"], cls.usd_per_session, "MAXIMUS_MODEL_USD_PER_SESSION"),
            Path(given["SPENT_FILE"]).expanduser() if given["SPENT_FILE"] else None,
            _usd(given["USD_IN_ALL"], 0, "MAXIMUS_MODEL_USD_IN_ALL") if given["USD_IN_ALL"] else None,
            given["KEY_LIMIT"] != "none",
        )


def _usd(text: str, usual: float, name: str) -> float:
    try:
        amount = float(text) if text else usual
    except ValueError:
        amount = 0.0
    if not 0 < amount <= MOST_USD:
        raise BadSettings(f"{name} must be a number of USD above 0 and up to {MOST_USD:g}")
    return amount


def model_key(env: Mapping[str, str]) -> str | None:
    """``MAXIMUS_MODEL_KEY``, or what is in ``MAXIMUS_MODEL_KEY_FILE``. Platforms give secrets as files."""
    key, file = (env.get(f"MAXIMUS_MODEL_KEY{end}", "").strip() for end in ("", "_FILE"))
    if not file:
        return key or None
    if key:
        raise BadSettings("set MAXIMUS_MODEL_KEY or MAXIMUS_MODEL_KEY_FILE, not both")
    try:
        found = Path(file).read_text("utf-8").strip()
    except (OSError, ValueError):
        found = ""
    if not found:
        raise BadSettings("MAXIMUS_MODEL_KEY_FILE names no file with a key")
    return found


def hosted_address(env: Mapping[str, str], hosted: Hosted, key: str | None) -> str:
    """Where the service is. The key and the pictures go there, so nobody else may read them on the way."""
    if key is None or not re.fullmatch(r"[!-~]+", key):
        raise BadSettings("a hosted model needs its key, in MAXIMUS_MODEL_KEY or MAXIMUS_MODEL_KEY_FILE")
    url = env.get("MAXIMUS_MODEL_URL", "").strip() or SERVICES[hosted.service]
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname or "", parts.port
    except ValueError:  # such as a port that is no number
        host = ""
    if not host or re.search(r"[?#@\s]", url):
        raise BadSettings("MAXIMUS_MODEL_URL is only an address, without a name, a password or a key")
    if parts.scheme != "https" and not (parts.scheme == "http" and is_only_here(host)):
        raise BadSettings("the address of a hosted model must start with https://")
    return url


def _is_service(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").rstrip(".")
    except ValueError:
        return False
    known = [urlsplit(address).hostname or "" for address in SERVICES.values()]
    return any(host == name or host.endswith(f".{name}") for name in known)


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
    hosted: Hosted | None = None  #: Set if the model runs at a service.
    ask_about_intent: bool = False  #: Whether the checking model judges steps that ``intent.py`` flags.
    review_thinking: str = "low"  #: How much a hosted model thinks in a review, see ``thin/review.py``.
    #: How much a hosted model thinks about a step that is not plain, see ``thin/effort.py``. ``none``: never.
    step_thinking: str = "low"
    thin: bool = True  #: Whether sessions use the loop in ``thin/``, and not the old one.
    #: Whether a device hears the host of a model that is not at a service: ``MAXIMUS_TELL_MODEL_HOST``.
    tell_model_host: bool = False

    @property
    def pictures_go_to(self) -> str | None:
        """The host that gets the pictures, if a device has to hear of it: a service, or one that was asked
        for with ``MAXIMUS_TELL_MODEL_HOST`` and is not this computer."""
        if self.hosted is not None:
            return self.hosted.host_of(self.model_url)
        host = urlsplit(self.model_url).hostname or ""
        return host if self.tell_model_host and host and not is_only_here(host) else None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        """Reads ``MAXIMUS_*``. The check model is the action model unless it is set."""

        def get(name: str) -> str | None:
            return env.get(name, "").strip() or None

        file, check_file = _file(get("MAXIMUS_MODEL_FILE")), _file(get("MAXIMUS_CHECK_MODEL_FILE"))
        hosted, key = Hosted.from_env(env), model_key(env)
        if hosted is not None:
            if file is None:
                raise BadSettings("a hosted model needs MAXIMUS_MODEL_FILE, which says how to ask it")
            if any(name.startswith("MAXIMUS_CHECK_MODEL") and env[name].strip() for name in env):
                raise BadSettings("a hosted model checks its steps itself, so set no MAXIMUS_CHECK_MODEL")
        model = get("MAXIMUS_MODEL") or (file.stem if file else None)
        url = hosted_address(env, hosted, key) if hosted else get("MAXIMUS_MODEL_URL")
        if model is None or url is None:
            raise BadSettings(
                "set MAXIMUS_MODEL_URL and MAXIMUS_MODEL or MAXIMUS_MODEL_FILE, or start with --demo"
            )
        check = get("MAXIMUS_CHECK_MODEL") or (check_file.stem if check_file else None)
        check_url = get("MAXIMUS_CHECK_MODEL_URL")
        for found in filter(None, (url, check_url)):
            if not found.startswith(("http://", "https://")):
                raise BadSettings("a model address must start with http:// or https://")
            if hosted is None and _is_service(found):
                raise BadSettings(
                    "this address is a hosted service. Set MAXIMUS_MODEL_SERVICE, so that it is asked with "
                    "the rules for privacy and within the limits for money"
                )
        if check_url and not check:
            raise BadSettings("MAXIMUS_CHECK_MODEL_URL needs MAXIMUS_CHECK_MODEL")
        read_ahead = yes_or_no(env, "MAXIMUS_READ_AHEAD")
        minutes = get("MAXIMUS_WATCH_MINUTES") or "30"
        if not (minutes.isascii() and minutes.isdigit() and int(minutes[:5]) <= MOST_MINUTES):
            raise BadSettings(f"MAXIMUS_WATCH_MINUTES must be a whole number from 0 to {MOST_MINUTES}")
        reviews = (get("MAXIMUS_REVIEW_THINKING") or cls.review_thinking).lower()
        if reviews not in THINKING:
            raise BadSettings(f"MAXIMUS_REVIEW_THINKING must be one of: {', '.join(THINKING)}")
        steps = (get("MAXIMUS_STEP_THINKING") or cls.step_thinking).lower()
        if steps not in THINKING:
            raise BadSettings(f"MAXIMUS_STEP_THINKING must be one of: {', '.join(THINKING)}")
        return cls(
            model,
            url,
            key,
            check,
            check_url or (url if check else None),
            get("MAXIMUS_CHECK_MODEL_KEY") or (key if not check_url else None),
            file,
            check_file,
            read_ahead,
            int(minutes),
            hosted,
            yes_or_no(env, "MAXIMUS_ASK_ABOUT_INTENT"),
            reviews,
            steps,
            _is_thin(env),
            yes_or_no(env, "MAXIMUS_TELL_MODEL_HOST"),
        )


def _is_thin(env: Mapping[str, str]) -> bool:
    """The thin loop does the work, unless ``MAXIMUS_LOOP=old`` asks for the one before it."""
    loop = env.get("MAXIMUS_LOOP", "").strip().lower()
    if loop not in ("", "thin", "old"):
        raise BadSettings("MAXIMUS_LOOP can only be thin or old")
    return loop != "old"


def yes_or_no(env: Mapping[str, str], name: str) -> bool:
    """Something that is off unless it is set to yes."""
    text = env.get(name, "").strip().lower() or "no"
    if text not in ("yes", "no"):
        raise BadSettings(f"{name} can only be yes or no")
    return text == "yes"


def _file(text: str | None) -> Path | None:
    """A model's file. Its name without ``.json`` is the name of the model, unless another one is set."""
    if text is None:
        return None
    if not text.endswith(".json"):
        raise BadSettings("a model's file must end in .json")
    return Path(text)


@dataclass(frozen=True)
class SecondHearing:
    """A model on this computer that hears each utterance once more, as a whole, when it has ended."""

    kind: str  #: One of :data:`SECOND_KINDS`.
    program: Path | None = None  #: That the server starts. "same" asks the first recogniser again.
    patience: float = 0.9  #: How many seconds later than the first text the second one may come.
    words: tuple[str, ...] = ()  #: That the person often says, such as the names of apps.

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SecondHearing | None:
        """Reads ``MAXIMUS_SPEECH_SECOND*`` and ``MAXIMUS_SPEECH_WORDS_FILE``."""
        kind, program, patience, words = (
            env.get(f"MAXIMUS_SPEECH_{name}", "").strip()
            for name in ("SECOND", "SECOND_PROGRAM", "SECOND_MS", "WORDS_FILE")
        )
        if not kind:
            if program or patience or words:
                raise BadSettings(
                    "MAXIMUS_SPEECH_SECOND_ settings and MAXIMUS_SPEECH_WORDS_FILE need MAXIMUS_SPEECH_SECOND"
                )
            return None
        if kind not in SECOND_KINDS:
            raise BadSettings(f"MAXIMUS_SPEECH_SECOND can only be one of: {', '.join(SECOND_KINDS)}")
        if (kind == "same") == bool(program):
            raise BadSettings("MAXIMUS_SPEECH_SECOND_PROGRAM is for llama and nemo, and they need it")
        if patience and not (patience.isdecimal() and MIN_PATIENCE_MS <= int(patience) <= MAX_PATIENCE_MS):
            raise BadSettings(
                f"MAXIMUS_SPEECH_SECOND_MS must be from {MIN_PATIENCE_MS} to {MAX_PATIENCE_MS} milliseconds"
            )
        seconds = int(patience) / 1000 if patience else cls.patience
        started = _speech_program(program, "MAXIMUS_SPEECH_SECOND_PROGRAM")
        return cls(kind, started, seconds, _likely_words(words))


def _likely_words(name: str) -> tuple[str, ...]:
    """One in each line. A long list makes a model hear these words where nobody said them."""
    if not name:
        return ()
    try:
        lines = [line.strip() for line in Path(name).read_text(encoding="utf-8").splitlines()]
    except (OSError, ValueError) as error:
        raise BadSettings(f"MAXIMUS_SPEECH_WORDS_FILE cannot be read: {type(error).__name__}") from None
    words = tuple(line for line in lines if line and not line.startswith("#"))
    if len(words) > MOST_WORDS or any(len(word) > LONGEST_WORD or not word.isprintable() for word in words):
        raise BadSettings(
            f"MAXIMUS_SPEECH_WORDS_FILE can have {MOST_WORDS} lines of {LONGEST_WORD} characters at most"
        )
    return words


@dataclass(frozen=True)
class SpeechSettings:
    """Where the speech recogniser is that the operator runs."""

    url: str
    model: str | None = None
    key: str | None = field(default=None, repr=False)
    provider: str = "vllm"
    file: Path | None = None  #: Of the speech model. It names the provider instead.
    program: Path | None = None  #: On this computer. The server starts it, and gives it an address and a key.
    beside: Beside | None = field(default=None, repr=False)  #: That program, once the server has started it.
    second: SecondHearing | None = None  #: Hears each utterance once more.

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
        program = _speech_program(env.get("MAXIMUS_SPEECH_PROGRAM", "").strip(), "MAXIMUS_SPEECH_PROGRAM")
        second = SecondHearing.from_env(env)
        if program is not None:
            if url or key:
                raise BadSettings(
                    "MAXIMUS_SPEECH_PROGRAM needs no MAXIMUS_SPEECH_URL and no MAXIMUS_SPEECH_KEY"
                )
            name = model or (file.stem if file else None)
            return cls("", name, None, provider or cls.provider, file, program, second=second)
        if url is None:
            if model or key or provider or file or second:
                raise BadSettings("the other MAXIMUS_SPEECH_ settings need MAXIMUS_SPEECH_URL")
            return None
        _check_speech_address(url)
        if key is not None and not (key.isascii() and key.isprintable()):
            raise BadSettings("MAXIMUS_SPEECH_KEY has characters that no key has")
        name = model or (file.stem if file else None)
        return cls(url, name, key, provider or cls.provider, file, second=second)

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


def _speech_program(name: str, setting: str) -> Path | None:
    if not name:
        return None
    path = Path(name)
    if not (path.is_absolute() and path.is_file() and os.access(path, os.X_OK)):
        raise BadSettings(f"{setting} must be the full path of a program that can be started")
    return path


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
