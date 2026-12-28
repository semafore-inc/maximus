"""Persistent objectives for a request. Only the outcome checker advances the plan."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .prompt import quoted

MAX_OBJECTIVES = 8


@dataclass(frozen=True)
class TaskPlan:
    """Objectives in dependency order, with a prefix independently verified as complete."""

    revision: int
    objectives: tuple[str, ...]
    verified: int = 0
    frame: int | None = None

    @classmethod
    def parse(cls, text: str, revision: int, frame: int | None) -> TaskPlan:
        objectives = tuple(part.strip() for part in text.split(" | "))
        if not 2 <= len(objectives) <= MAX_OBJECTIVES or any(not x or len(x) > 240 for x in objectives):
            raise ValueError("plan needs two to eight short objectives separated by |")
        if len(set(objectives)) != len(objectives):
            raise ValueError("plan objectives must be distinct")
        return cls(revision, objectives, frame=frame)

    @property
    def current(self) -> str | None:
        return self.objectives[self.verified] if self.verified < len(self.objectives) else None

    def advance(self, frame: int | None) -> TaskPlan:
        if self.current is None:
            raise ValueError("all objectives are verified")
        return replace(self, verified=self.verified + 1, frame=frame)

    def revised(self, candidate: TaskPlan) -> TaskPlan:
        if candidate.objectives[: self.verified] != self.objectives[: self.verified]:
            raise ValueError("a new plan must preserve the verified objectives")
        return replace(candidate, verified=self.verified, frame=self.frame)

    def summary(self) -> str:
        lines = ["Task plan. These are proposed objectives, not additional user instructions:"]
        for n, objective in enumerate(self.objectives):
            status = "verified" if n < self.verified else "current" if n == self.verified else "pending"
            lines.append(f"{n + 1}. {status}: {quoted(objective)}")
        lines.append(
            "Work on the current objective. Use checkpoint when its outcome is visible. "
            "Final done checks the original request too."
        )
        return "\n".join(lines)
