"""The other ways in which the model of a session can be asked, besides the quick one for plain steps."""

from __future__ import annotations

from dataclasses import dataclass

from ..models import ActionModel, ForThinking, PerSession
from ..settings import THINKING, Settings
from .effort import Effort


@dataclass(frozen=True)
class Minds:
    """What is not there is not used."""

    think: ActionModel | None = None  #: Thinks before it gives a step, or a plan.
    hard: ActionModel | None = None  #: Thinks more. ``think`` takes its place.
    judge: ActionModel | None = None  #: Says for whom words were, without thinking.

    @property
    def can_think(self) -> bool:
        """Whether anybody can think about a step."""
        return self.think is not None

    def for_steps(self, effort: Effort) -> ActionModel | None:
        """Who is asked for a step with this much thought. ``None`` for the quick model."""
        return {Effort.QUICK: None, Effort.THINK: self.think, Effort.HARD: self.hard or self.think}[effort]


def minds_from(settings: Settings, model: ActionModel) -> Minds:
    """Those of one session. ``model`` is the one of that session, so that its limits hold for all of them."""
    judge = model.for_checks() if isinstance(model, PerSession) else model
    if settings.step_thinking == "none" or not isinstance(model, ForThinking):
        return Minds(judge=judge)
    more = THINKING[min(THINKING.index(settings.step_thinking) + 1, len(THINKING) - 1)]
    return Minds(model.for_thinking(settings.step_thinking), model.for_thinking(more), judge)
