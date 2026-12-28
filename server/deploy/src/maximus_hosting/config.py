"""Settings from the environment. A wrong one stops the start, and no value is ever printed."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from maximus_server.models.openrouter import rules_from
from maximus_server.models.profile import DEFAULT, Profile, read_profile
from maximus_server.settings import BadSettings, Door, Hosted, hosted_address, model_key, yes_or_no

from .engines import Command
from .entry import read_public_key

ENTRIES = ("semafore", "grants", "token")
DEMO = "demo"
_FALSE = frozenset({"", "0", "off", "false", "no"})
#: With a hosted model, a slow answer says nothing about this copy, and fewer sessions would not make it faster.
NEVER_SLOW = 60.0
_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,62}")


@dataclass(frozen=True)
class ModelService:
    """The model runs at a hosted service instead of beside this server, so no GPU is needed here."""

    hosted: Hosted
    url: str
    key: str = field(repr=False)
    reads_ahead: bool = False

    @property
    def pictures_go_to(self) -> str:
        """The host name of the service. The app tells it to the person."""
        return self.hosted.host_of(self.url)

    @classmethod
    def from_env(cls, env: Mapping[str, str], model: str, profile: Profile) -> ModelService | None:
        """``None`` if ``MAXIMUS_MODEL_SERVICE`` is not set."""
        hosted = Hosted.from_env(env)
        if hosted is None:
            if env.get("MAXIMUS_MODEL_URL", "").strip():
                raise BadSettings("MAXIMUS_MODEL_URL needs MAXIMUS_MODEL_SERVICE here")
            return None
        if model == DEMO:
            raise BadSettings("MAXIMUS_MODEL_SERVICE needs a model of models/ in MAXIMUS_HOSTED_MODEL")
        key = model_key(env)
        url = hosted_address(env, hosted, key)
        rules_from(profile, hosted)  # stops the start if nobody says how to ask it
        ahead = env.get("MAXIMUS_READ_AHEAD", "").strip().lower() or "no"
        if ahead not in ("yes", "no"):
            raise BadSettings("MAXIMUS_READ_AHEAD can only be yes or no")
        return cls(hosted, url, key or "", ahead == "yes")


@dataclass(frozen=True)
class Hosting:
    """How this copy of the server runs. Times are in seconds."""

    entry: str
    model: str
    port: int = 8765
    host: str = "0.0.0.0"  # noqa: S104 - in a container, and every session needs an entry
    token: str | None = field(default=None, repr=False)
    grant_key: str | None = None
    places: int = 8
    slow: float = 0.8  #: No new session while answers take longer than this to begin.
    stop: float = 4.5  #: Semafore ends a container 5 s after it asked it to stop.
    idle: float | None = 600.0
    rest: float = 1800.0  #: Who has done nothing for this long makes room, once every place is taken.
    ready: float = 1700.0  #: How long the models may take to load.
    engines: tuple[Command, ...] = ()
    speech: str | None = None
    profile: Profile = DEFAULT  #: How the model has to be asked.
    service: ModelService | None = None
    ask_about_intent: bool = False  #: Whether the model judges steps that the rules of the server doubt.

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Hosting:
        """Reads ``MAXIMUS_*`` and ``PORT``."""
        _no_recording(env)
        entry = env.get("MAXIMUS_ENTRY", "").strip()
        if entry not in ENTRIES:
            raise BadSettings(f"set MAXIMUS_ENTRY to one of: {', '.join(ENTRIES)}")
        token = Door.from_env({"MAXIMUS_TOKEN": env.get("MAXIMUS_TOKEN", "")}).token
        if (entry == "token") != (token is not None):
            raise BadSettings("MAXIMUS_TOKEN belongs to MAXIMUS_ENTRY=token, and is needed there")
        key = env.get("MAXIMUS_GRANT_KEY", "").strip().replace("\\n", "\n") or None
        if (entry == "grants") != (key is not None):
            raise BadSettings("MAXIMUS_GRANT_KEY belongs to MAXIMUS_ENTRY=grants, and is needed there")
        if key is not None:
            _check_key(key)
        model = env.get("MAXIMUS_HOSTED_MODEL", "").strip()
        if not _NAME.fullmatch(model):
            raise BadSettings("set MAXIMUS_HOSTED_MODEL to the name of a file in models/, or to demo")
        profile = DEFAULT if model == DEMO else read_profile(_file(env, model))
        service = ModelService.from_env(env, model, profile)
        if entry == "semafore" and service is not None and service.hosted.spent_file is not None:
            raise BadSettings("no folder lasts there, so MAXIMUS_MODEL_SPENT_FILE cannot remember what was spent")
        return cls(
            entry=entry,
            model=model,
            port=int(_number(env, "PORT", 8765, 0, 65535)),
            host=env.get("MAXIMUS_LISTEN", "").strip() or cls.host,
            token=token,
            grant_key=key,
            places=int(_number(env, "MAXIMUS_PLACES", cls.places, 1, 256)),
            slow=_number(env, "MAXIMUS_SLOW_SECONDS", NEVER_SLOW if service else cls.slow, 0.05, 60),
            stop=_number(env, "MAXIMUS_STOP_SECONDS", cls.stop, 1, 600),
            # Behind a gateway, the gateway watches this.
            idle=None if entry == "semafore" else _number(env, "MAXIMUS_IDLE_SECONDS", 600, 5, 86400),
            rest=_number(env, "MAXIMUS_REST_MINUTES", cls.rest / 60, 1, 1440) * 60,
            ready=_number(env, "MAXIMUS_READY_SECONDS", cls.ready, 1, 7200),
            engines=_engines(env, None if model == DEMO or service else model),
            speech=env.get("MAXIMUS_SPEECH", "").strip() or None,
            profile=profile,
            service=service,
            ask_about_intent=yes_or_no(env, "MAXIMUS_ASK_ABOUT_INTENT"),
        )


def _check_key(key: str) -> None:
    try:
        read_public_key(key)
    except ValueError:
        raise BadSettings("MAXIMUS_GRANT_KEY must be the public key of the sign-in service") from None


def _no_recording(env: Mapping[str, str]) -> None:
    """The runtime can record sessions if the environment says so. This server never may."""
    for name in ("SEMAFORE_RECORDING", "SEMAFORE_TIMELINE", "SEMAFORE_RECORD"):
        if env.get(name, "").strip().lower() not in _FALSE:
            raise BadSettings(f"{name} is on. This server does not record sessions")


def _number(env: Mapping[str, str], name: str, default: float, low: float, high: float) -> float:
    text = env.get(name, "").strip()
    try:
        number = float(text) if text else default
    except ValueError:
        number = float("nan")
    if not low <= number <= high:
        raise BadSettings(f"{name} must be a number from {low:g} to {high:g}")
    return number


def _file(env: Mapping[str, str], model: str) -> Path:
    file = Path(env.get("MAXIMUS_MODELS", "").strip() or "/opt/maximus/models") / f"{model}.json"
    if not file.is_file():
        raise BadSettings(f"there is no model {model}")
    return file


def _engines(env: Mapping[str, str], model: str | None) -> tuple[Command, ...]:
    """The programs that run beside the server: the model, and speech recognition if it is one."""
    beside: list[Command] = []
    if model is not None:
        weights = env.get("MAXIMUS_WEIGHTS", "").strip() or "/semaphore/artifacts/model"
        beside.append(vision(_file(env, model), weights))
    if text := env.get("MAXIMUS_SPEECH_ENGINE", "").strip():
        beside.append(_helper(text))
    return tuple(beside)


def vision(file: Path, weights: str) -> Command:
    """The command that serves a model of ``models/``."""
    try:
        about = json.loads(file.read_text("utf-8"))
        extra, gpus = about["serve"], about.get("gpus", 1)
    except (OSError, ValueError, KeyError, TypeError):
        raise BadSettings(f"the file of the model {file.stem} cannot be read") from None
    if not isinstance(extra, list) or not all(isinstance(word, str) for word in extra):
        raise BadSettings(f"the file of the model {file.stem} has no list of options")
    if type(gpus) is not int or gpus < 1:
        raise BadSettings(f"the file of the model {file.stem} has no number of GPUs")
    together = ("--tensor-parallel-size", str(gpus)) if gpus > 1 else ()
    return Command(
        "vision",
        (
            "vllm",
            "serve",
            weights,
            "--host",
            "127.0.0.1",
            "--port",
            "{port}",
            "--served-model-name",
            file.stem,
            "--disable-uvicorn-access-log",
            *together,
            *extra,
        ),
        "/health",
    )


def _helper(text: str) -> Command:
    try:
        found = json.loads(text)
        words, health = found["command"], found.get("health", "/health")
        if not words or not all(isinstance(word, str) for word in (*words, health)):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise BadSettings('MAXIMUS_SPEECH_ENGINE must look like {"command": ["program", "--port", "{port}"]}') from None
    return Command("speech", tuple(words), health)
