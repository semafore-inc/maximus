"""Which models to compare, from a TOML file, and how each is made: by the server's own code.

```toml
[[model]]
name = "small"                 # as the report calls it
provider = "openrouter"        # a hosted service that the server knows, or "vllm" for a model server
model = "maker/model"          # its name there
file = "deploy/models/x.json"  # optional: the model's file, read as the server reads it
providers = "maker/fp8"        # openrouter: who is asked there, the first choice first
thinking = "none"              # openrouter: none, minimal, low, medium, high, xhigh or max
url = "http://127.0.0.1:8000/v1"  # vllm: where the model server is
roles = ["action", "check"]    # what it is asked. Both, if left out
usd_per_m_input = 0.10         # optional prices, for the estimate before anything is sent
usd_per_m_cached = 0.02
usd_per_m_output = 0.40

[[pair]]
fast = "small"
deep = "other"
rule = "unsure"                # or "wrong". See pair.py
```
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from maximus_server.conversation import CHARS_PER_TOKEN, PICTURE_TOKENS
from maximus_server.models.making import hosted_from, model_from
from maximus_server.models.profile import DEFAULT, Profile, read_profile
from maximus_server.settings import (
    SERVICES,
    THINKING,
    BadSettings,
    Hosted,
    hosted_address,
    is_only_here,
    model_key,
)

from .cases import CaseSet
from .pair import RULES
from .run import ROLES, Price

VLLM = "vllm"
MOST_USD = 1000.0
#: Made-up prices for the scripted models of ``--dry-run``, so that the tables of cost are filled.
DRY_SMALL, DRY_DEEP = Price(0.1, 0.02, 0.4), Price(2.0, 0.5, 8.0)
SPENT_FILE = "spent-modeleval.json"
#: Rough sizes of a check, for the estimate: its rules and form, and a line for each item.
_CHECK_TEXT_TOKENS, _CHECK_ITEM_TOKENS = 450, 20
_KEYS = frozenset({
    "name", "provider", "model", "file", "providers", "thinking", "url", "roles",
    "usd_per_m_input", "usd_per_m_cached", "usd_per_m_output",
})  # fmt: skip


class BadConfig(ValueError):
    """A file of models that cannot be used, or a model that cannot be made."""


@dataclass(frozen=True)
class ModelConfig:
    """One model to compare."""

    name: str
    provider: str
    model: str | None = None
    file: Path | None = None
    providers: str | None = None
    thinking: str | None = None
    url: str | None = None
    roles: tuple[str, ...] = ROLES
    price: Price | None = None

    @property
    def hosted(self) -> bool:
        """Whether asking it sends the cases away from this computer, where somebody may charge for them."""
        if self.provider != VLLM:
            return True
        return not is_only_here(urlsplit(self.url or "").hostname or "")


@dataclass(frozen=True)
class PairConfig:
    """A small model first, and a stronger one by a rule."""

    fast: str
    deep: str
    rule: str


@dataclass(frozen=True)
class Config:
    """Everything a run compares."""

    models: tuple[ModelConfig, ...]
    pairs: tuple[PairConfig, ...] = ()


def _price(about: Mapping[str, Any], name: str) -> Price | None:
    given = {key: about.get(f"usd_per_m_{key}") for key in ("input", "cached", "output")}
    if given["input"] is None and given["output"] is None:
        return None
    for key, usd in given.items():
        if usd is not None and (isinstance(usd, bool) or not isinstance(usd, int | float) or usd < 0):
            raise BadConfig(f"{name}: usd_per_m_{key} must be a number of USD")
    if given["input"] is None or given["output"] is None:
        raise BadConfig(f"{name}: a price needs usd_per_m_input and usd_per_m_output")
    cached = given["input"] if given["cached"] is None else given["cached"]
    return Price(float(given["input"]), float(cached), float(given["output"]))


def _model(about: object) -> ModelConfig:
    if not isinstance(about, Mapping) or not isinstance(about.get("name"), str) or not about["name"].strip():
        raise BadConfig("every model needs a name")
    name = about["name"].strip()
    if unknown := sorted(about.keys() - _KEYS):
        raise BadConfig(f"{name}: unknown keys: {', '.join(unknown)}")
    provider = about.get("provider")
    if provider not in (*SERVICES, VLLM):
        raise BadConfig(f"{name}: provider can only be one of: {', '.join((*SERVICES, VLLM))}")
    texts = {key: about.get(key) for key in ("model", "file", "providers", "thinking", "url")}
    if not all(text is None or (isinstance(text, str) and text.strip()) for text in texts.values()):
        raise BadConfig(f"{name}: model, file, providers, thinking and url are texts")
    if provider == VLLM and (not texts["url"] or not texts["model"]):
        raise BadConfig(f"{name}: a model server needs its url and the model's name there")
    if provider != VLLM and not (texts["model"] or texts["file"]):
        raise BadConfig(f"{name}: a hosted model needs its name there, in model, or the model's file")
    if texts["thinking"] is not None and texts["thinking"] not in THINKING:
        raise BadConfig(f"{name}: thinking must be one of: {', '.join(THINKING)}")
    roles = about.get("roles", list(ROLES))
    if not isinstance(roles, list) or not roles or not set(roles) <= set(ROLES):
        raise BadConfig(f"{name}: roles can only hold: {', '.join(ROLES)}")
    return ModelConfig(
        name, provider, texts["model"], Path(texts["file"]).expanduser() if texts["file"] else None,
        texts["providers"], texts["thinking"], texts["url"], tuple(roles), _price(about, name),
    )  # fmt: skip


def config_from(about: Mapping[str, Any]) -> Config:
    """Checks what a file says. Raises :class:`BadConfig`."""
    found = about.get("model", [])
    if not isinstance(found, list) or not found:
        raise BadConfig("the file names no model: it needs at least one [[model]]")
    models = tuple(_model(one) for one in found)
    names = [model.name for model in models]
    if len(set(names)) < len(names):
        raise BadConfig("a name of a model stands twice")
    pairs = []
    for one in about.get("pair", []):
        if not isinstance(one, Mapping) or one.keys() != {"fast", "deep", "rule"}:
            raise BadConfig("a pair has fast, deep and rule, and nothing else")
        if missing := [one[key] for key in ("fast", "deep") if one[key] not in names]:
            raise BadConfig(f"a pair names a model that is not in the file: {missing[0]}")
        if one["rule"] not in RULES:
            raise BadConfig(f"the rule of a pair can only be one of: {', '.join(RULES)}")
        pairs.append(PairConfig(one["fast"], one["deep"], one["rule"]))
    return Config(models, tuple(pairs))


def read_config(file: Path) -> Config:
    """Reads the file of models."""
    try:
        about = tomllib.loads(file.read_text("utf-8"))
    except (OSError, ValueError):
        raise BadConfig(f"{file} cannot be read as TOML") from None
    return config_from(about)


def _profile(model: ModelConfig) -> Profile:
    return read_profile(model.file) if model.file is not None else DEFAULT


def needs_key(model: ModelConfig) -> bool:
    """Whether it cannot be asked without ``MAXIMUS_MODEL_KEY``."""
    return model.provider != VLLM


def build(model: ModelConfig, env: Mapping[str, str], budget: float, out: Path) -> Any:
    """The server's own client for this model.

    A hosted one counts what it spends, as in the server, and stops at ``budget`` USD: for the day, the
    session and in all, remembered in a file in ``out`` so that a second run does not start at zero.
    """
    try:
        profile = _profile(model)
        key = model_key(env)
        if model.provider == VLLM:
            return model_from(profile, model.model or "", model.url or "", api_key=key)
        hosted = Hosted(
            model.provider, model.model, model.providers, model.thinking,
            usd_per_day=budget, usd_per_session=budget, spent_file=out / SPENT_FILE, usd_in_all=budget,
        )  # fmt: skip
        return hosted_from(profile, hosted, hosted_address(env, hosted, key), key or "")
    except BadSettings as bad:
        raise BadConfig(f"{model.name}: {bad}") from None


@dataclass(frozen=True)
class Estimate:
    """What asking one model everything would be, roughly."""

    questions: int
    input_tokens: int
    output_tokens: int
    usd: float | None  #: ``None`` without a price.


def estimate(cases: CaseSet, model: ModelConfig) -> Estimate:
    """From the sizes of the questions and the accepted answers. It is on the high side: nothing is taken as
    reused, and a model that thinks is counted with all the room that its file gives it for that."""
    questions = [q for case in cases.cases for q in case.questions] if "action" in model.roles else []
    checks = cases.checks if "check" in model.roles else ()
    think = _profile(model).think_tokens if model.file is not None and model.thinking != "none" else 0
    read = sum(q.conversation.tokens for q in questions)
    read += sum(2 * PICTURE_TOKENS + _CHECK_TEXT_TOKENS for _ in checks)
    written = sum(math.ceil(len(q.answer) / CHARS_PER_TOKEN) + think for q in questions)
    written += sum(_CHECK_ITEM_TOKENS * len(check.truth) + think for check in checks)
    usd = model.price.of(read, 0, written) if model.price is not None else None
    return Estimate(len(questions) + len(checks), read, written, usd)


class Purse:
    """Stops a run at a limit, whoever counts the cost. The server's own limits hold as well."""

    def __init__(self, limit: float) -> None:
        self.limit, self.spent = limit, 0.0

    @property
    def full(self) -> bool:
        """Whether nothing more may be asked."""
        return self.spent >= self.limit

    def add(self, usd: float) -> None:
        """One question's cost."""
        self.spent += usd


__all__ = [
    "BadConfig",
    "Config",
    "Estimate",
    "ModelConfig",
    "PairConfig",
    "Purse",
    "build",
    "estimate",
    "read_config",
]
