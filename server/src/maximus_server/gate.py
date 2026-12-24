"""Which proposed steps go to the device now, later, or not at all.

This only keeps poor proposals from being sent. Whether a step is safe is decided on the device.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .messages import Action
from .refusals import allows, does, forbidden
from .rules import needs_finished_speech
from .seeing import Frame
from .tasks import same_step

NO_PICTURE = Frame(0, 0, 1, "", b"")


@dataclass(frozen=True)
class Refusal:
    """A "no" to a step. What was being said ``during`` it began too early to take it back."""

    action: Action
    during: str | None

    def covers(self, action: Action) -> bool:
        """Whether an action is that step, or another way to do the same."""
        return same_step(action, self.action) or bool(does(action) & does(self.action))


@dataclass
class Gate:
    """Remembers what was refused, what may already have run, and what is waiting."""

    queue: list[tuple[Action, Frame]] = field(default_factory=list)
    doubtful: dict[str, Action] = field(default_factory=dict)  # by step id: may have run
    refusals: tuple[Refusal, ...] = ()

    def clear(self) -> None:
        """Forgets all of it."""
        self.queue = []
        self.doubtful = {}
        self.refusals = ()

    def refuse(self, action: Action, *, during: str | None) -> None:
        """The person or the device said no to a step."""
        self.refusals = (*self.refusals, Refusal(action, during))

    def heard(self, utterance: str, words: str) -> None:
        """The person finished saying something. Only that can take back a "no", and only one from before."""
        self.refusals = tuple(
            r for r in self.refusals if r.during == utterance or not allows(r.action, words)
        )

    def objection(self, action: Action, frame: Frame | None, request: str) -> tuple[str, str] | None:
        """Why a step must not be sent: a word for the counters, and a reason for the model."""
        if frame is None and action.kind != "note":
            return "no_picture", "there is no picture yet"
        if forbidden(action, request):
            return "forbidden", "the person said not to"
        if any(r.covers(action) for r in self.refusals):
            return "refused", "it was refused before"
        if any(same_step(action, a) for a in self.doubtful.values()):
            return "may_have_run", "it may already have run. Ask the person"
        return None

    def must_wait(self, action: Action, *, speaking: bool) -> bool:
        """Whether a step has to wait for more words. Later steps then wait behind it."""
        return bool(self.queue) or (speaking and needs_finished_speech(action))

    def take(self, *, speaking: bool) -> tuple[Action, Frame] | None:
        """The next waiting step that may go now."""
        if not self.queue or (speaking and needs_finished_speech(self.queue[0][0])):
            return None
        first, *self.queue = self.queue
        return first
