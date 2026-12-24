"""Which proposed steps go to the device now, later, or not at all.

This only keeps poor proposals from being sent. Whether a step is safe is decided on the device.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .messages import Action
from .rules import forbidden, needs_finished_speech
from .seeing import Frame
from .tasks import same_step

NO_PICTURE = Frame(0, 0, 1, "", b"")


@dataclass
class Gate:
    """Remembers what was refused, what may already have run, and what is waiting."""

    queue: list[tuple[Action, Frame]] = field(default_factory=list)
    doubtful: dict[str, Action] = field(default_factory=dict)  # by step id: may have run
    refused: list[Action] = field(default_factory=list)
    held_until: float | None = None  # after "no...", until more is said

    def clear(self) -> None:
        """Forgets all of it."""
        self.queue = []
        self.doubtful = {}
        self.refused = []
        self.held_until = None

    def objection(self, action: Action, frame: Frame | None, request: str) -> tuple[str, str] | None:
        """Why a step must not be sent: a word for the counters, and a reason for the model."""
        if frame is None and action.kind != "note":
            return "no_picture", "there is no picture yet"
        if forbidden(action, request):
            return "forbidden", "the person said not to"
        if any(same_step(action, a) for a in self.refused):
            return "refused", "it was refused before"
        if any(same_step(action, a) for a in self.doubtful.values()):
            return "may_have_run", "it may already have run. Ask the person"
        return None

    def must_wait(self, action: Action, *, speaking: bool) -> bool:
        """Whether a step has to wait for more words. Later steps then wait behind it."""
        if self.queue or self.held_until is not None:
            return True
        return speaking and needs_finished_speech(action)

    def take(self, *, speaking: bool) -> tuple[Action, Frame] | None:
        """The next waiting step that may go now."""
        if not self.queue or (speaking and needs_finished_speech(self.queue[0][0])):
            return None
        first, *self.queue = self.queue
        return first
