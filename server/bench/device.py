"""A scripted person and computer: speaks a case, moves the pointer, carries out steps, sends pictures."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from maximus_server import messages as m
from maximus_server.rules import plain
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.speech import Timed, speak

from .cases import Case, clean
from .world import State, draw, perform

START_MS = 300  #: The first word, after the first picture.
BETWEEN_MS = 1200  #: Silence between two sentences.
ACT_S = 0.06  #: How long the computer takes to carry out a step.
SHOW_S = 0.12  #: How long the screen takes to change and be sent.
REST = (985, 985)  #: Where the pointer rests.


@dataclass(frozen=True)
class Done:
    """A step that the device was sent."""

    at: float  #: Milliseconds since the start.
    rev: int
    action: m.Action
    used: str  #: The label or the keys.
    status: str


@dataclass(frozen=True)
class Script:
    """A case's speech on the clock. Times are in milliseconds since the start."""

    updates: tuple[Timed, ...]
    points: tuple[tuple[int, int, int], ...]  #: When, x, y.
    cue: int | None  #: When the word that makes the request clear is heard.
    correction: int | None


def script(case: Case) -> Script:
    """Works out what happens when."""
    updates: list[Timed] = []
    points: list[tuple[int, int, int]] = [(0, *REST)]
    marks: dict[str, int] = {}
    start = START_MS
    places = {i.label: i.center for i in case.app.view(case.start)}
    pointing = {word: places[label] for word, label in case.pointing}
    for number, sentence in enumerate(case.speech):
        said = speak(clean(sentence), start=start, utterance=f"u{number + 1}")
        tokens = [t for t in sentence.split() if t != "|"]
        for index, token in enumerate(tokens):
            for mark in "^~":
                if mark in token:
                    marks[mark] = said[index].at
            began = said[-1].update.words[index].at
            if began is not None and plain(clean(token)) in pointing:
                points += [(began - 40, *pointing[plain(clean(token))]), (began + 500, *REST)]
        updates += said
        start = said[-1].at + BETWEEN_MS
    return Script(tuple(updates), tuple(points), marks.get("^"), marks.get("~"))


@dataclass
class Device:
    """Connect ``session`` before calling :meth:`play`."""

    case: Case
    session: LiveSession | None = None
    state: State = field(default_factory=dict)
    frames: dict[int, State] = field(default_factory=dict)
    done: list[Done] = field(default_factory=list)
    drawings: list[m.Action] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    first: dict[int, float] = field(default_factory=dict)  #: The first step of each ``rev``.
    _rev: int = 1
    _zero: float = 0.0

    def __post_init__(self) -> None:
        self.state = self.case.start
        self._zero = asyncio.get_running_loop().time()

    def now(self) -> float:
        """Milliseconds since the start."""
        return (asyncio.get_running_loop().time() - self._zero) * 1000

    async def play(self) -> None:
        """Shows the screen, then speaks and points."""
        plan = script(self.case)
        events = [(u.at, 1, u) for u in plan.updates] + [(p[0], 0, p) for p in plan.points]
        self._show()
        for at, _, event in sorted(events, key=lambda e: e[:2]):
            await asyncio.sleep(max(0.0, at - self.now()) / 1000)
            if isinstance(event, Timed):
                self._live().heard(event.update)
            else:
                self._live().pointer(m.Pointer(1, *(event[0], 1, event[1], event[2])))

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        """What the session sends."""
        if topic == m.TASK:
            self._rev = data["rev"]
            self.states.append(data["state"])
        elif topic == m.ACTION:
            self._start(data)

    def _start(self, data: dict[str, Any]) -> None:
        action, rev, at = _action(data), data["rev"], self.now()
        self.first.setdefault(rev, at)
        loop = asyncio.get_running_loop()
        if action.draws:
            self.drawings.append(action)
            loop.call_soon(self._answer, data["id"], "done")
        else:
            loop.call_later(ACT_S, self._perform, data["id"], action, rev, at)

    def _perform(self, name: str, action: m.Action, rev: int, at: float) -> None:
        used = "+".join(action.keys or ()) or (action.target.label if action.target else action.kind)
        if rev < self._rev:
            status = "cancelled"
        else:
            self.state, status = perform(self.case.app, self.state, action)
        self.done.append(Done(at, rev, action, used, status))
        self._answer(name, status)
        asyncio.get_running_loop().call_later(SHOW_S, self._show)

    def _answer(self, name: str, status: str) -> None:
        self._live().result(m.Result(1, name, status, max(self.frames)))

    def _show(self) -> None:
        number = len(self.frames) + 1
        self.frames[number] = self.state
        picture = draw(self.case.app, self.state)
        self._live().picture(Frame(number, int(self.now()), 1, "image/png", picture))

    def _live(self) -> LiveSession:
        if self.session is None:
            raise RuntimeError("connect a session first")
        return self.session


def _action(data: dict[str, Any]) -> m.Action:
    """The action as the device reads it from the message."""
    target = data.get("target")
    plain_fields = {
        k: data[k] for k in ("x", "y", "x2", "y2", "w", "h", "dx", "dy", "text", "app") if k in data
    }
    return m.Action(
        data["kind"],
        **plain_fields,
        target=m.Target(target["label"], target["role"]) if target else None,
        keys=tuple(data["keys"]) if "keys" in data else None,
    )
