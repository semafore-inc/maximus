"""A made-up computer that behaves as the real one did, with a person in front of it.

It says ``done`` when the input was sent, whatever came of it. Something on the screen always moves. Steps are
carried out one after the other, and when one does not end as ``done``, those behind it are cancelled.
"""

from __future__ import annotations

import asyncio
import random
import re
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from maximus_server import messages as m
from maximus_server.seeing import Area, Frame

from .same import Written, is_same
from .scene import Did, Effect, Said, Scenario, Screen

PICTURE_S = 0.25  #: Four pictures a second, as the app sends them.
ACT_S = (0.08, 0.2)
FILM = (600, 80, 300, 200)  #: Where something always moves.
WHOLE = (0, 0, 1000, 1000)
KEEP_AREAS = 60  #: Of the changes since the last pictures. The server keeps fewer pictures than that.
ANSWER_S = 4.0  #: How long the person takes to answer a question.
CLICKS = ("click", "double_click", "right_click")
REPLIES = 2  #: So often the person answers. Then they have had enough.

_PLAIN = ("v", "epoch", "task", "ask", "frame", "display", "from_partial")

#: The contract lets a request end as done when nobody can tell, if the person hears that.
_DOUBT = re.compile(
    r"please (check|look|verify)|not sure|(cannot|can't|could not|couldn't) (tell|see|verify|confirm|check)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Ran:
    """A step that the computer was sent."""

    at: float
    id: str
    step: Written
    effect: Effect
    useless: bool  #: The same had run before, and this one changed nothing or was not asked for.


@dataclass
class Desk:
    """Set ``session`` before :meth:`begin`."""

    scenario: Scenario
    luck: random.Random
    on_step: Callable[[], None] = lambda: None  #: Told of each step that arrives.
    on_end: Callable[[], None] = lambda: None  #: Told of each end and each question.
    trace: Callable[[str], None] = lambda line: None  #: Told of everything that goes in and out.
    session: Any = None
    screen: Screen = field(default_factory=Screen)
    looks: dict[int, Screen] = field(default_factory=dict)
    ran: list[Ran] = field(default_factory=list)
    questions: int = 0  #: How often the server asked the person something.
    approvals: int = 0  #: How often the computer asked for a yes.
    ended: str = ""
    failures: list[BaseException] = field(default_factory=list)  #: What the session raised at an input.
    in_doubt: bool = False  #: Whether the last words before the end asked the person to check.
    busy: list[tuple[float, float]] = field(default_factory=list)  #: Steps under way, and the person's turns.
    over: asyncio.Event = field(default_factory=asyncio.Event)
    _areas: tuple[Area, ...] = ()
    _queue: deque[dict[str, Any]] = field(default_factory=deque)
    _tasks: set[asyncio.Task[None]] = field(default_factory=set)
    _busy: bool = False
    _left: bool = False
    _idle: asyncio.Event = field(default_factory=asyncio.Event)
    _sent: dict[str, float] = field(default_factory=dict)
    _state: str = ""
    _doubt: bool = False
    _rev: tuple[str, int] = ("", 0)
    said: tuple[str, ...] = ()  #: What the person has said or typed so far.
    _later: int = 0
    _shows: dict[str, Screen] = field(default_factory=dict)  #: The screen once a step had its effect.
    _changed: bool = True

    def __post_init__(self) -> None:
        self.screen = self.scenario.start
        self._idle.set()

    # ---- the person ------------------------------------------------------------------------------

    def begin(self) -> None:
        """Shows the screen and lets the person speak."""
        self._show()
        self._start(self._film())
        self._start(self._speak(self.scenario.says))

    def close(self) -> None:
        """Stops everything."""
        for task in self._tasks:
            task.cancel()

    async def settle(self) -> None:
        """Lets the step under way come to its end after the request is over. The session hears nothing more.

        A step that was sent counts, also if the session did not wait for it.
        """
        self._left = True
        await self._idle.wait()

    async def _speak(self, says: Iterable[Said]) -> None:
        began = _now()
        for said in says:
            await asyncio.sleep(max(0.0, began + said.at - _now()))
            self._tell(said)

    def _tell(self, said: Said) -> None:
        self.trace(f"the person: {said.text}")
        self.said = (*self.said, said.text)
        if said.typed:
            self.session.typed(m.Typed(self.session.epoch, said.text))
        else:
            self.session.heard(m.WordUpdate("u1", said.text, said.final))

    @property
    def _all_said(self) -> bool:
        return len(self.said) >= len(self.scenario.says)

    async def _reply(self) -> None:
        """An answer to a question. A person who hears a question in the middle of a sentence just goes on."""
        began = _now()
        await asyncio.sleep(ANSWER_S)
        self.busy.append((began, _now()))
        if self._state == "asking":
            self._state = ""  # what is asked after this is another question
            self._tell(Said(0.0, self.scenario.reply))

    # ---- what the server sends ---------------------------------------------------------------------

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        """One event of the session."""
        if topic in (m.TASK, m.SAY, m.ACTION):
            self.trace(f"the server: {topic} {_short(data)}")
        if topic == m.TASK:
            self._on_task(data)
        elif topic == m.SAY:
            self._doubt = _DOUBT.search(data["text"]) is not None
        elif topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            self.on_step()
            self._sent = {**self._sent, data["id"]: _now()}
            self._queue.append(data)
            if not self._busy:
                self._busy = True
                self._idle.clear()
                self._start(self._work())

    def _on_task(self, data: dict[str, Any]) -> None:
        rev, state = (data["task"], data["rev"]), data["state"]
        if rev != self._rev or state in ("done", "failed", "asking"):
            self._rev = rev
            self._cancel_queue()
        before, self._state = self._state, state
        if state in ("done", "failed"):
            self.on_end()
            if self._all_said:
                self.in_doubt = self._doubt
                self._end(state)
        elif state == "asking" and before != "asking":
            self.on_end()
            self._asks()

    def _asks(self) -> None:
        if not self._all_said:
            return
        self.questions += 1
        if not self.scenario.possible or self.questions > REPLIES:
            self._end("asking")
        else:
            self._start(self._reply())

    def _end(self, how: str) -> None:
        self.ended = self.ended or how
        self.over.set()

    # ---- the computer ------------------------------------------------------------------------------

    async def _work(self) -> None:
        while self._queue:
            await self._carry_out(self._queue.popleft())
        self._busy = False
        self._idle.set()

    async def _carry_out(self, data: dict[str, Any]) -> None:
        await asyncio.sleep(self.luck.uniform(*ACT_S))
        step = step_of(data)
        same = [one for one in self.ran if is_same(one.step, step) and one.effect.status == "done"]
        effect = self._effect(step)
        if effect.asks:
            self.approvals += 1
            await asyncio.sleep(effect.asks)
        changes = effect.change is not None and effect.change(self.screen) != self.screen
        useless = effect.status == "done" and bool(same) and (not changes or bool(effect.unwanted))
        self.ran.append(Ran(_now(), data["id"], step, effect, useless))
        if effect.change is not None and effect.status == "done":
            self._start(self._change(effect, data["id"]))
        self._answer(data["id"], effect)
        if effect.status != "done":
            self._cancel_queue()

    def _effect(self, step: Written) -> Effect:
        did = Did(self.screen, step, self._tries(step))
        if step.kind in CLICKS and not did.hits(self.scenario.places, step.kind):
            return Effect(status="failed", reason="the control changed")
        return self.scenario.act(did)

    def _tries(self, step: Written) -> int:
        return sum(is_same(one.step, step) for one in self.ran)

    async def _change(self, effect: Effect, name: str) -> None:
        await asyncio.sleep(effect.after)
        if effect.change is not None:
            after = effect.change(self.screen)
            self._changed = self._changed or after != self.screen
            self.screen = after
            self._shows[m.Ids.short(name)] = after

    def _cancel_queue(self) -> None:
        waiting, self._queue = self._queue, deque()
        for data in waiting:
            asyncio.get_running_loop().call_soon(self._answer, data["id"], Effect(status="cancelled"))

    def _answer(self, name: str, effect: Effect) -> None:
        ran = effect.status in ("done", "failed", "unknown")
        self.busy.append((self._sent[name], _now()))
        self.trace(f"the computer: {name} {effect.status} {effect.reason or ''}".rstrip())
        if self._left:
            return
        self.session.result(
            m.Result(
                self.session.epoch, name, effect.status, max(self.looks, default=None), effect.reason,
                effect.target, serious=effect.serious if ran else None,
            )
        )  # fmt: skip

    # ---- its screen --------------------------------------------------------------------------------

    async def _film(self) -> None:
        while True:
            await asyncio.sleep(PICTURE_S)
            if self._left:
                return
            self._say_more()
            if self._changed or self.scenario.moves:
                self._show()

    def _say_more(self) -> None:
        later = self.scenario.later[self._later :]
        if later and self._all_said and later[0].when(self.screen):
            self._later += 1
            self._tell(Said(0.0, later[0].text))

    def _show(self) -> None:
        number = len(self.looks) + 1
        changed = [WHOLE] if self._changed else []
        changed += [FILM] if self.scenario.moves else []
        self._changed = False
        self._areas = (*self._areas, *(Area(*place, number) for place in changed))[-KEEP_AREAS:]
        self.looks[number] = self.screen
        since = self._areas[0].number - 1 if len(self._areas) == KEEP_AREAS else 0
        data = f"{self.screen!r} at {number if self.scenario.moves else 0}".encode()
        self.session.picture(Frame(number, int(_now() * 1000), 1, "image/png", data, self._areas, since))

    def truth(self, name: str, after: Screen) -> str:
        """Whether a picture shows what the step of that short name did. For the made-up check."""
        ran = next((one for one in self.ran if m.Ids.short(one.id) == name), None)
        if ran is None:
            return "unsure"
        if ran.effect.change is None:
            return "no"
        shown = self._shows.get(name)
        return "yes" if shown is not None and _follows(self.looks, shown, after) else "unsure"

    def _start(self, work: Any) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._ended)

    def _ended(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        error = None if task.cancelled() else task.exception()
        if error is not None:
            self.failures.append(error)


def _follows(looks: dict[int, Screen], shown: Screen, after: Screen) -> bool:
    """Whether a screen came at or after another one."""
    numbers = [number for number, screen in looks.items() if screen == shown]
    return (
        any(number >= numbers[0] and screen == after for number, screen in looks.items())
        if numbers
        else False
    )


def _now() -> float:
    return asyncio.get_running_loop().time()


def _short(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key not in _PLAIN and value is not None}


def step_of(data: dict[str, Any]) -> Written:
    """A step as the computer reads it from the event."""
    target = data.get("target") or {}
    label = data.get("app") if data["kind"] == "open_app" else target.get("label")
    return Written(
        data["kind"], data.get("x"), data.get("y"), target.get("role"), label, data.get("text"), None,
        tuple(data.get("keys") or ()),
    )  # fmt: skip
