"""A scripted person and computer: speaks a case, moves the pointer, carries out steps, sends pictures."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from maximus_server import messages as m
from maximus_server.rules import plain
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.speech import Timed, speak

from .cases import Case, clean
from .world import State, draw, perform

START_MS = 300  #: The first word.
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
    starts: tuple[int, ...]  #: When each sentence starts.
    cue: int | None  #: When the word that makes the request clear is heard.
    correction: int | None


def script(case: Case) -> Script:
    """Works out what happens when."""
    updates: list[Timed] = []
    points: list[tuple[int, int, int]] = [(0, *REST)]
    marks: dict[str, int] = {}
    starts: list[int] = []
    start = START_MS
    places = {i.label: i.center for i in case.app.view(case.start)}
    pointing = {word: places[label] for word, label in case.pointing}
    for number, sentence in enumerate(case.speech):
        starts.append(start)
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
    return Script(tuple(updates), tuple(points), tuple(starts), marks.get("^"), marks.get("~"))


@dataclass
class Device:
    """Connect ``session`` before calling :meth:`play`."""

    case: Case
    session: LiveSession | None = None
    mark: str = ""  #: Makes this run's pictures different from those of every other run.
    state: State = field(default_factory=dict)
    frames: dict[int, State] = field(default_factory=dict)
    done: list[Done] = field(default_factory=list)
    drawings: list[m.Action] = field(default_factory=list)
    drawn: list[float] = field(default_factory=list)  #: When each drawing arrived.
    states: list[str] = field(default_factory=list)
    unasked: int = 0  #: Steps sent while no request was open.
    _rev: int = 1
    _ask: int = 0
    _opened: int = 0  #: The number that opened the current request.
    _wanted: frozenset[int] = frozenset()  #: Numbers that were not answered with ``ignored``.
    _began: dict[str, int] = field(default_factory=dict)  #: Unfinished tasks, and the number they began with.
    _ends: int = 0  #: The number of a ``done`` or ``failed`` that waits for newer speech to be ignored.
    _open: bool = False
    _talking: bool = False
    _zero: float = 0.0
    _free: float = 0.0  #: When the last step so far is over, on the loop's clock.

    def __post_init__(self) -> None:
        self.state = self.case.start
        self._zero = asyncio.get_running_loop().time()

    def now(self) -> float:
        """Milliseconds since the start."""
        return (asyncio.get_running_loop().time() - self._zero) * 1000

    async def play(self) -> None:
        """Speaks and points."""
        plan = script(self.case)
        events: list[tuple[int, int, Callable[[], None]]] = [
            *((at, 0, self._speak_up) for at in plan.starts),
            *((p[0], 1, partial(self._point, *p)) for p in plan.points),
            *((u.at, 2, partial(self._hear, u.update)) for u in plan.updates),
        ]
        for at, _, happen in sorted(events, key=lambda e: e[:2]):
            await asyncio.sleep(max(0.0, at - self.now()) / 1000)
            happen()

    def _speak_up(self) -> None:
        """New speech opens a request, and the screen is sent only while one is open."""
        self._ask += 1
        self._wanted |= {self._ask}
        self._talking = True
        self._live().control(m.Control(1, "asked", self._ask))
        if not self._open:
            self._open, self._opened, self._ends = True, self._ask, 0
            self._wanted, self._began = frozenset({self._ask}), {}
            self._show()

    def _hear(self, update: m.WordUpdate) -> None:
        self._talking = not update.final
        self._live().heard(update)

    def _point(self, at: int, x: int, y: int) -> None:
        self._live().pointer(m.Pointer(1, at, 1, x, y))

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        """What the session sends."""
        if topic in (m.SPEED, m.LOOK):
            return  # numbers for the person and a wish for a sharp view: they belong to no request
        if data.get("ask", 0) < self._opened:
            self.unasked += topic != m.SAY and data.get("state") not in ("done", "failed", "ignored")
            if topic == m.ACTION:
                asyncio.get_running_loop().call_soon(self._answer, data["id"], "stale")
        elif topic == m.TASK:
            self._rev = data["rev"]
            self.states.append(data["state"])
            self._note(data["task"], data["state"], data["ask"])
        elif topic == m.ACTION:
            self._start(data)

    def _note(self, task: str, state: str, ask: int) -> None:
        """When a request closes. See "When a request is open" in the contract."""
        if state == "ignored":
            self._wanted -= {ask}
            earlier = any(began < ask for name, began in self._began.items() if name != task)
            closes = ask == self._ask and not earlier
        elif state in ("done", "failed"):
            self._began.pop(task, None)
            self._ends, closes = ask, False
        else:
            self._began.setdefault(task, ask)
            self._ends, closes = 0, False
        closes = closes or (self._ends > 0 and self._ends >= max(self._wanted, default=0))
        if closes and not self._talking:
            self._open = False

    def _start(self, data: dict[str, Any]) -> None:
        action, rev, at = _action(data), data["rev"], self.now()
        loop = asyncio.get_running_loop()
        if not self._open:
            self.unasked += 1
            loop.call_soon(self._answer, data["id"], "stale")
        elif action.draws:
            self.drawings.append(action)
            self.drawn.append(at)
            loop.call_soon(self._answer, data["id"], "done")
        else:
            self._free = max(self._free, loop.time()) + ACT_S  # one after another, as on the real device
            loop.call_at(self._free, self._perform, data["id"], action, rev, at)

    def _perform(self, name: str, action: m.Action, rev: int, at: float) -> None:
        used = name_of(action)
        if rev < self._rev:
            status = "cancelled"
        else:
            self.state, status = perform(self.case.app, self.state, action)
        self.done.append(Done(at, rev, action, used, status))
        self._answer(name, status)
        asyncio.get_running_loop().call_later(SHOW_S, self._show)

    def _answer(self, name: str, status: str) -> None:
        self._live().result(m.Result(1, name, status, max(self.frames, default=None)))

    def _show(self) -> None:
        if not self._open:
            return
        number = len(self.frames) + 1
        self.frames[number] = self.state
        picture = draw(self.case.app, self.state, self.mark)
        self._live().picture(Frame(number, int(self.now()), 1, "image/png", picture))

    def _live(self) -> LiveSession:
        if self.session is None:
            raise RuntimeError("connect a session first")
        return self.session


def name_of(action: m.Action) -> str:
    """The keys or the label that an action uses."""
    return "+".join(action.keys or ()) or (action.target.label if action.target else action.kind)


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
