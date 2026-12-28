"""What semafore offers only after 0.1.1. The server runs with both, and does without on the older one."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from typing import Any, Literal

import semafore as sf

log = logging.getLogger("maximus.runtime")

#: Pictures from one device. An older semafore takes one a second, of 256 KiB at most.
PICTURES_PER_SECOND = 4
PICTURE_BYTES = 1024 * 1024
OLDER_PICTURE_BYTES = 256 * 1024

HAS_LIVE_SPEECH = hasattr(sf.models, "StreamingTranscriber")
HAS_LIMITS = hasattr(sf, "InputLimits")
HAS_AREAS = hasattr(sf.Context, "picture")
#: How many pictures a second the installed semafore hands on. It drops the others.
RATE = PICTURES_PER_SECOND if HAS_LIMITS else 1


@dataclass(frozen=True)
class Runtime:
    """The semafore that runs, and what it lets through from one device."""

    semafore: str
    rate: int  #: Pictures a second.
    picture_bytes: int  #: The most for one picture.
    areas: bool  #: Whether a device may send only what changed of a picture.
    live_speech: bool

    def told(self) -> dict[str, str | int | bool]:
        """For ``runtime`` in ``maximus.ready``."""
        return {
            "semafore": self.semafore,
            "rate": self.rate,
            "bytes": self.picture_bytes,
            "areas": self.areas,
        }

    def tell(self) -> None:
        """Writes it to the log, with a warning if it is the older one."""
        areas = "only what changed" if self.areas else "always whole"
        say = log.info if self.rate == PICTURES_PER_SECOND else log.warning
        say(
            "semafore %s: pictures %d a second, of at most %d KiB, %s%s",
            self.semafore, self.rate, self.picture_bytes // 1024, areas,
            "" if self.rate == PICTURES_PER_SECOND else f". A newer one takes {PICTURES_PER_SECOND} a second",
        )  # fmt: skip


#: The first semafore with everything that the server uses. It is not on the package index yet.
NEWER = "0.2.0"
#: The semafore that all lock files name: the newest release. ``tests/test_which_runtime.py`` holds them to it
LOCKED = "0.1.1"
#: What a build from the lock files runs with. Raise both when the lock files name a newer semafore.
FROM_LOCKS = Runtime(LOCKED, rate=1, picture_bytes=OLDER_PICTURE_BYTES, areas=False, live_speech=False)


def runtime() -> Runtime:
    """What the installed semafore gives."""
    size = PICTURE_BYTES if HAS_LIMITS else OLDER_PICTURE_BYTES
    return Runtime(
        version("semafore"), RATE, size, areas=HAS_LIMITS and HAS_AREAS, live_speech=HAS_LIVE_SPEECH
    )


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
