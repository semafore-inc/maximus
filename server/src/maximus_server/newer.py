"""What semafore offers only after 0.1.1. The server runs with both, and does without on the older one."""

from __future__ import annotations

from collections.abc import Callable
from importlib.metadata import version
from typing import Any, Literal

import semafore as sf

#: Pictures from one device. An older semafore takes one a second, of 256 KiB at most.
PICTURES_PER_SECOND = 4
PICTURE_BYTES = 1024 * 1024

HAS_LIVE_SPEECH = hasattr(sf.models, "StreamingTranscriber")
HAS_LIMITS = hasattr(sf, "InputLimits")


class NeedsNewerSemafore(RuntimeError):
    """The installed semafore cannot do this."""

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} needs a newer semafore than the installed {version('semafore')}")


def on(agent: sf.Agent, pattern: str, keep: Literal["all", "latest"]) -> Callable[[Any], Any]:
    """``agent.on``, in order where semafore can do that. :mod:`~maximus_server.ordering` covers the rest."""
    options: dict[str, Any] = {"keep": keep} if HAS_LIVE_SPEECH else {}
    return agent.on(pattern, **options)


def picture_limits() -> dict[str, Any]:
    """Options for the agent that let a device send its screen more often."""
    if not HAS_LIMITS:
        return {}
    limits: Any = vars(sf)["InputLimits"]
    return {"input_limits": limits(images_per_second=PICTURES_PER_SECOND, image_bytes=PICTURE_BYTES)}
