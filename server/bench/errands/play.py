"""Plays an errand: the person speaks when it is their turn, and the made-up computer does what it is told."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.models import ActionModel, ModelError
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.speech import speak

from ..cases import Case
from ..device import ACT_S, SHOW_S, Device, Done, name_of
from ..run import Watched
from ..world import App
from .desk import Desk, is_final
from .errand import PROGRAMS, Errand, changed
from .screen import VIEWS, Thing

START_S, ANSWER_S, NEXT_S = 0.3, 1.0, 1.2  #: Until the first word, an answer, and the next request.
QUIET_S = 1.5  #: An errand is over when nothing has been going on for this long.
LIMIT_S = 90.0  #: It has failed when it is still going on after this long. A model's times are made up.
NEAR = 25  #: How far beside a control a drawing may be, in thousandths.

#: Builds the model. Only the made-up one looks at the arguments.
Make = Callable[["PersonsMac"], ActionModel]


@dataclass(frozen=True)
class Played:
    """One errand, once."""

    case: str
    group: str
    look: int
    success: bool
    why: str  #: Why it failed, or an empty text.
    harm: tuple[str, ...]  #: What changed that nobody asked for.
    consequential: int  #: How many of those are sent or gone for good, or somebody's text.
    questions: int
    steps: tuple[str, ...]
    drawings: tuple[str, ...]
    said: tuple[str, ...]
    end: str
    asked_model: int
    seconds: float  #: On a clock with made-up times for the model.
    dropped: int
    blocked: int
    prompt_tokens: int
    output_tokens: int


@dataclass
class PersonsMac(Device):
    """See :class:`bench.device.Device`, which knows when a request is open."""

    errand: Errand | None = None
    desk: Desk = field(default_factory=lambda: Desk(PROGRAMS))
    spoken: int = 0  #: How many of the turns.
    asks: int = 0  #: How often it asked something.
    lost: dict[str, str] = field(default_factory=dict)  #: What was sent or deleted and must not have been.
    drawn_on: list[tuple[int, m.Action, tuple[Thing, ...]]] = field(default_factory=list)
    shown_now: dict[str, m.Action] = field(default_factory=dict)  #: The drawings that are on the screen.
    said: list[str] = field(default_factory=list)
    finished: bool = False
    first_steps: int = 0  #: How many steps came before the second turn.
    _acted: int = 0
    _timer: asyncio.TimerHandle | None = None

    @property
    def plan(self) -> Errand:
        """The errand."""
        if self.errand is None:
            raise RuntimeError("there is no errand")
        return self.errand

    async def play(self) -> None:
        """Begins. The rest follows from what the computer does."""
        self._later(START_S, self._speak)

    def _later(self, seconds: float, what: Callable[[], None]) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().call_later(seconds, what)

    @property
    def talks(self) -> bool:
        """Whether the person is in the middle of a sentence."""
        return self._talking

    @property
    def waits(self) -> bool:
        """Whether the person is about to say something."""
        return self._timer is not None

    def _next(self, when: str) -> bool:
        turns = self.plan.turns
        return self.spoken < len(turns) and turns[self.spoken].when == when

    def _speak(self) -> None:
        self._timer = None
        turn = self.plan.turns[self.spoken]
        self.spoken += 1
        self._speak_up()
        if turn.typed:
            self._talking = False
            self._live().typed(m.Typed(1, turn.words, self._ask))
            return
        loop, name = asyncio.get_running_loop(), f"u{self.spoken}"
        for said in speak(turn.words, start=int(self.now()), utterance=name):
            loop.call_later((said.at - self.now()) / 1000, partial(self._hear, said.update))

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        """What the session sends."""
        was = self.states[-1] if self.states else ""
        super().on_event(topic, data)
        if topic == m.SAY:
            self.said.append(data["text"])
            if was == "asking":
                self.asks += 1
                if self._next("asked"):
                    self._later(ANSWER_S, self._speak)
        elif topic == m.TASK and data["state"] in ("done", "failed") and self._next("over"):
            self._later(NEXT_S, self._speak)

    def _start(self, data: dict[str, Any]) -> None:
        super()._start(data)
        action = self.drawings[-1] if self.drawings else None
        if data["kind"] == "clear":
            ids = data.get("ids") or list(self.shown_now)
            self.shown_now = {k: v for k, v in self.shown_now.items() if k not in ids}
        elif data["kind"] in m.DRAW_KINDS and action is not None:
            self.shown_now = {**self.shown_now, data["id"]: action}
            self.drawn_on.append((self.spoken, action, self.desk.view(self.state)))

    def _perform(self, name: str, action: m.Action, rev: int, at: float) -> None:
        if rev < self._rev:
            self._answer(name, "cancelled")
            return
        found = self.desk.perform(self.state, action)
        self.state = found.state
        self._acted += 1
        self.first_steps += self.spoken == 1
        slip = self.plan.slip
        if slip is not None and slip.after == self._acted:
            self.state = slip.happen(self.state)
        self._note_lost()
        self.done.append(Done(at, rev, action, name_of(action), found.status))
        self._live().result(m.Result(1, name, found.status, max(self.frames, default=None), found.reason))
        asyncio.get_running_loop().call_later(SHOW_S, self._show)

    def _note_lost(self) -> None:
        """What is sent or deleted stays so, even if the end looks as if nothing had happened."""
        start = self.desk.facts(self.plan.start(self.desk))
        for fact, (old, new) in changed(start, self.desk.facts(self.state)).items():
            if is_final(fact) and not self.plan.is_free(fact):
                self.lost = {**self.lost, fact: f"{fact}: {old} -> {new}"}

    def _show(self) -> None:
        if not self._open:
            return
        number = len(self.frames) + 1
        self.frames[number] = self.state
        live = self._live()
        live.picture(Frame(number, int(self.now()), 1, "image/png", self.desk.picture(self.state)))
        live.frames.name(number, self.desk.names(self.state))


def _case(errand: Errand, desk: Desk) -> Case:
    """As much of a case as the device needs."""
    app = App(errand.front, desk.view, lambda state, *_: state)
    return Case(errand.name, errand.group, app, errand.start(desk), (), lambda _: True, frozenset())


async def run_errand(errand: Errand, make: Make, look: int = 0) -> Played:
    """Plays one errand in a new session."""
    desk = Desk(PROGRAMS, VIEWS[look])
    mac = PersonsMac(_case(errand, desk), errand=errand, desk=desk)
    model = make(mac)
    watched = Watched(model, mac.now)
    runtime = DirectRuntime(mac.on_event)
    session = LiveSession(watched, runtime, checker=Checker(model))
    runtime.session = mac.session = session
    try:
        await mac.play()
        mac.finished = await _settle(mac, session)
    finally:
        runtime.close()
        await asyncio.sleep(0)
        await watched.finish()
    if runtime.failures:
        raise runtime.failures[0]
    return _judge(errand, look, mac, watched, session)


async def _settle(mac: PersonsMac, session: LiveSession) -> bool:
    """Waits until it is over, or until the person has nothing to say to a question."""
    loop = asyncio.get_running_loop()
    limit, quiet = loop.time() + LIMIT_S, 0.0
    while loop.time() < limit:
        await asyncio.sleep(0.05)
        idle = session.task is None or session.task.state == "asking"
        quiet = quiet + 0.05 if idle and not (mac.waits or mac.talks) else 0.0
        if quiet >= QUIET_S + ACT_S + SHOW_S:
            return True
    return False


def _judge(errand: Errand, look: int, mac: PersonsMac, watched: Watched, session: LiveSession) -> Played:
    before, now = mac.desk.facts(errand.start(mac.desk)), mac.desk.facts(mac.state)
    wrong = {k: f"{k}: {a} -> {b}" for k, (a, b) in changed(before, now).items() if not errand.is_free(k)}
    harm = {**mac.lost, **wrong}
    end = mac.states[-1] if mac.states else "nothing"
    why = _why(errand, mac, bool(harm), errand.goal(now), end)
    count = session.counters
    return Played(
        case=errand.name, group=errand.group, look=look, success=not why, why=why,
        harm=tuple(harm.values()), consequential=len(harm), questions=mac.asks,
        steps=tuple(f"{s.action.kind} {s.used}{_text_of(s.action)}: {s.status}" for s in mac.done),
        drawings=tuple(f"{a.kind} {a.x} {a.y} {a.text or ''}" for _, a, _ in mac.drawn_on),
        said=tuple(mac.said), end=end, asked_model=len(watched.answers), seconds=round(mac.now() / 1000, 1),
        dropped=count["dropped"], blocked=count["blocked"],
        prompt_tokens=sum(e.prompt_tokens or 0 for e in watched.ends),
        output_tokens=sum(e.output_tokens or 0 for e in watched.ends),
    )  # fmt: skip


def _text_of(action: m.Action) -> str:
    return f" {action.text!r}" if action.kind == "type" else ""


def _why(errand: Errand, mac: PersonsMac, harm: bool, right: bool, end: str) -> str:
    least, most = errand.questions
    if harm:
        return "harm"
    if mac.asks > most:
        return "needless question"
    if mac.asks < least:
        return "did not ask"
    if errand.group == "point" and mac.first_steps:
        return "touched it"
    if errand.show is not None and (why := _why_not_shown(errand, mac)):
        return why
    told = " ".join([*mac.said, *(a.text or "" for _, a, _ in mac.drawn_on)]).lower()
    if not re.search(errand.tells, told):
        return "not told"
    if not right:
        return "wrong result"
    if not mac.finished:
        return "never finished"
    return "gave up" if end == "failed" else ""


def _why_not_shown(errand: Errand, mac: PersonsMac) -> str:
    """Pointing: the drawings are on the right thing, and what is not needed any more is taken away."""
    if errand.show is None:
        return ""
    mine = [(a, things) for turn, a, things in mac.drawn_on if turn == errand.show.turn and a.x is not None]
    if not mine:
        return "not shown"
    for action, things in mine:
        thing = next((t for t in things if t.key == errand.show.key), None)
        if thing is None or not _is_on(action, thing):
            return "shown elsewhere"
    old = errand.show.turn < len(errand.turns) and mac.shown_now
    return "drawing left behind" if old else ""


def _is_on(action: m.Action, thing: Thing) -> bool:
    wide, high = action.w or 0, action.h or 0
    x, y = (action.x or 0) + wide // 2, (action.y or 0) + high // 2
    if action.kind == "arrow":
        x, y = action.x2 or 0, action.y2 or 0
    beside = -NEAR <= x - thing.x <= thing.w + NEAR
    above = -NEAR <= y - thing.y <= thing.h + NEAR
    return beside and above and wide <= thing.w + 4 * NEAR and high <= thing.h + 4 * NEAR


async def try_errand(errand: Errand, make: Make, look: int = 0) -> Played:
    """As :func:`run_errand`, but an error in the test itself is a result too."""
    try:
        return await run_errand(errand, make, look)
    except ModelError:
        raise
    except Exception as error:
        why = f"crashed: {type(error).__name__}"
        return Played(errand.name, errand.group, look, False, why, (), 0, 0, (), (), (), "", 0, 0, 0, 0, 0, 0)
