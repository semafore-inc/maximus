"""What the fast loop asks of the slow, thinking look at a request. Both sides are built against this file.

The loop acts without thinking. A reviewer thinks about whether that got anywhere. It runs beside the loop and
holds up no step, except that a request ends as done only after a review says so.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from .. import messages as m
from ..seeing import Frame


@dataclass(frozen=True)
class StepSeen:
    """One step, what the device said about it, and the screen around it."""

    action: m.Action
    status: str  #: As in the contract, such as ``done``, ``stale`` or ``refused``.
    reason: str = ""
    before: Frame | None = None
    after: Frame | None = None  #: ``None`` if no picture from after the step has come yet.


@dataclass(frozen=True)
class Look:
    """All that a review may go by."""

    request: str  #: Everything that the person has said or typed for this request, in order.
    steps: tuple[StepSeen, ...]
    latest: Frame | None
    says_done: bool = False  #: Whether the fast model says that everything is finished.
    earlier: tuple[str, ...] = ()  #: Lines about the requests before, for "do the same for June".


class Judged(Enum):
    """What a review found."""

    FINISHED = "finished"
    GOING_ON = "going_on"  #: On the way. Nothing has to change.
    OFF_TRACK = "off_track"  #: What was tried does not work. ``note`` says what to do instead.
    ASK = "ask"  #: Only the person can decide. ``question`` is for them.


@dataclass(frozen=True)
class Review:
    """The answer of a review."""

    judged: Judged
    note: str = ""  #: For the fast model, with its next picture.
    question: str = ""  #: For the person. Only with :attr:`Judged.ASK`.


class Reviewer(Protocol):
    """Thinks about how a request is going."""

    async def review(self, look: Look) -> Review:
        """May be cancelled at any time, as when the person speaks.

        Raises :class:`~maximus_server.models.ModelError` if there is no usable answer. That is never the same
        as :attr:`Judged.FINISHED`.
        """
        ...
