"""Settings from the environment. Keys are read here and nowhere else, and are never printed."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field


class BadSettings(ValueError):
    """A setting is missing or wrong."""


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
