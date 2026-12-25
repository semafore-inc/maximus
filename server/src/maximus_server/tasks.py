"""The request being worked on, its steps, and a log of what happened. In memory only."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from .messages import Action, TaskState
from .prompt import quoted

#: A second click this close to the first is taken for the same click.
SAME_PLACE = 15
#: Entries that hold what the person said, or what the model made of it.
FROM_WORDS = frozenset({"request", "changed", "restated", "said"})


@dataclass(frozen=True)
class Task:
    """One request. ``rev`` rises when it changes, not when it gains detail."""

    id: str
    title: str
    started: float
    rev: int = 1
    state: TaskState = "listening"
    announced: bool = False
    began: int | None = None  #: The number under which the device first heard of it.
    frame: int | None = None  #: The picture when it began.
    named: bool = False  #: Whether the model gave the title.
    utterances: tuple[str, ...] = ()
    noes: tuple[str, ...] = ()  #: Left out as side talk, but they hold a "don't".
    failed_checks: int = 0
    setbacks: int = 0  #: Steps in a row that the device could not carry out.
    misses: int = 0  #: Steps in a row that ran but changed nothing.


@dataclass(frozen=True)
class Step:
    """One action that was sent. ``status`` is ``sent`` until the device answers."""

    id: str
    short: str
    task: str
    rev: int
    action: Action
    frame: int
    status: str = "sent"
    #: Pictures that had arrived when the result came, to tell a newer one apart.
    arrivals: int = 0
    after: int | None = (
        None  #: The newest picture that the device had then. Only a later one shows the effect.
    )
    sent: float = 0.0
    ended: float = 0.0
    verdict: str | None = None
    overdue: bool = False  #: No newer picture came in time. It is checked as soon as one does.
    assumed: bool = False  #: ``unknown`` only because the connection was lost. The device may still tell.

    @property
    def waiting(self) -> bool:
        """Whether the device still has to say how it ended."""
        return self.status == "sent" and not self.action.draws

    def ends(self, status: str, arrivals: int, now: float, *, after: int | None = None) -> Step:
        """This step with its result."""
        return replace(
            self,
            status=status,
            arrivals=arrivals,
            ended=now,
            after=after,
            verdict=None,
            assumed=False,
        )


def describe(action: Action) -> str:
    """An action in a few words, for the model."""
    kind = action.kind.replace("_", " ")
    if action.keys:
        return f"{kind} {'+'.join(action.keys)}"
    if action.app:
        return f"{kind} {quoted(action.app)}"
    if action.kind == "type" and action.target:
        return f"type {quoted((action.text or '')[:200])} into {quoted(action.target.label)}"
    if action.target:
        return f"{kind} {quoted(action.target.label)}"
    return kind


def told(action: Action) -> str:
    """What was done, for the person. Without the text, and without a claim that it worked."""
    label = quoted(action.target.label) if action.target else quoted(action.app or "")
    into = f" {label}" if action.target or action.app else ""
    match action.kind:
        case "key":
            return f"pressed {'+'.join(action.keys or ())}"
        case "type":
            return f"typed into{into}" if into else "typed"
        case "open_app":
            return f"asked to open{into}"
        case "scroll":
            return "scrolled"
        case "drag":
            return f"dragged{into}"
    return f"clicked{into}"


def same_step(a: Action, b: Action) -> bool:
    """Whether two actions would do the same thing in the same place."""
    if a.kind != b.kind or a.text != b.text or a.keys != b.keys or a.app != b.app:
        return False
    if (a.dx, a.dy) != (b.dx, b.dy):
        return False
    if a.x is None and b.x is None:
        return a.target == b.target  # the same text into another field is another step
    return near(a, b) or (a.target is not None and a.target == b.target and a.kind != "drag")


def same_place(a: Action, b: Action) -> bool:
    """As :func:`same_step`, but two buttons "Delete" in different places are two steps."""
    return same_step(a, b) and near(a, b)


def near(a: Action, b: Action) -> bool:
    """Whether two actions begin and end at the same place."""
    pairs = ((a.x, b.x), (a.y, b.y), (a.x2, b.x2), (a.y2, b.y2))
    return all(abs((p or 0) - (q or 0)) <= SAME_PLACE for p, q in pairs)


@dataclass(frozen=True)
class Entry:
    """One thing that happened. ``version`` rises by 1 with each entry."""

    version: int
    kind: str
    task: str
    rev: int
    detail: dict[str, Any] = field(default_factory=dict, repr=False)


class TaskLog:
    """What happened, in order. A voice model can follow the same log in the second version."""

    def __init__(self, keep: int = 400) -> None:
        self._entries: list[Entry] = []
        self._keep = keep
        self._began: dict[str, int] = {}  # the version when somebody began to say something
        self.version = 0

    def add(self, kind: str, task: str, rev: int, **detail: Any) -> None:
        """Adds an entry."""
        self.version += 1
        self._entries = [*self._entries, Entry(self.version, kind, task, rev, detail)][-self._keep :]

    def hears(self, utterance: str) -> None:
        """Somebody says something. What is noted from now on may come from these words."""
        if utterance not in self._began:
            self._began = {**dict(list(self._began.items())[-self._keep :]), utterance: self.version}

    def take_out(self, utterance: str) -> None:
        """Forgets what may come from these words. What was really done stays."""
        since = self._began.get(utterance, self.version)
        self._entries = [e for e in self._entries if e.version <= since or e.kind not in FROM_WORDS]

    def since(self, version: int) -> list[Entry]:
        """The entries after ``version``."""
        return [e for e in self._entries if e.version > version]

    def clear(self) -> None:
        """Forgets the entries. The version keeps rising, so that a reader notices."""
        self._entries, self._began = [], {}
        self.version += 1
