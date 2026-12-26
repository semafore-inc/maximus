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
HAS_AREAS = hasattr(sf.Context, "picture")
#: How many pictures a second the installed semafore hands on. It drops the others.
RATE = PICTURES_PER_SECOND if HAS_LIMITS else 1


class NeedsNewerSemafore(RuntimeError):
    """The installed semafore cannot do this."""

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} needs a newer semafore than the installed {version('semafore')}")


def on(agent: sf.Agent, pattern: str, keep: Literal["all", "latest"]) -> Callable[[Any], Any]:
    """``agent.on``, in order where semafore can do that. :mod:`~maximus_server.ordering` covers the rest."""
    options: dict[str, Any] = {"keep": keep} if HAS_LIVE_SPEECH else {}
    return agent.on(pattern, **options)


def picture_options() -> dict[str, Any]:
    """Options for the agent that let a device send its screen more often, and only what changed of it."""
    if not HAS_LIMITS:
        return {}
    limits: Any = vars(sf)["InputLimits"]
    often = {"input_limits": limits(images_per_second=PICTURES_PER_SECOND, image_bytes=PICTURE_BYTES)}
    return {**often, "changed_areas": True} if HAS_AREAS else often


def whole_picture(ctx: sf.Context, track: str) -> sf.Image | None:
    """The newest picture, if the device sent it whole. Otherwise see :func:`picture_in_parts`."""
    try:
        return ctx.image(track)
    except RuntimeError:
        if HAS_AREAS:
            return None  # it would have to be put together first
        raise


def picture_in_parts(ctx: sf.Context, track: str) -> Any:
    """The newest picture as a ``semafore.Picture``, or ``None``."""
    return ctx.picture(track) if HAS_AREAS else None  # type: ignore[attr-defined]
