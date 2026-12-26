"""Plays the live cases against the live server's own session, instead of the small loop in :mod:`bench.live`.

The screen, the cases and what counts as success are the same. What differs is who decides when the model is
asked, what it is shown, and what becomes of its lines: here that is the code that people use.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncGenerator, Mapping
from typing import Any

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.conversation import Conversation
from maximus_server.models import ActionModel, End
from maximus_server.prompt import quoted
from maximus_server.runtime import Options
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime

from .live import TICK_S, MakeLive, Watcher, _Play, _why
from .live_cases import ANSWER_S, Live
from .world import State, draw

ACT_S = 0.06  #: How long the computer takes to carry out a step.
_ITEM = re.compile(r"^\[(\w+)\]", re.MULTILINE)


class Waiting(Watcher):
    """The fake model of these cases, which also says what it waits for. It takes its time to answer."""

    def __init__(self, case: Live, states: Mapping[int, State], *, hasty: bool = False) -> None:
        super().__init__(case, states, hasty=hasty)
        self._text = quoted(case.request)

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`bench.live.Watcher`."""
        await asyncio.sleep(ANSWER_S)
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            yield f"wait {self._text}\n" if piece == "wait\n" else piece


class _Truth:
    """A check that is always right, so that only the watching is judged."""

    name = "truth"

    def __init__(self, on: _Play) -> None:
        self._on = on

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """Yes to every step, and the truth about the whole request."""
        right = self._on.case.ends and self._on.case.goal(self._on.state)
        for label in dict.fromkeys(_ITEM.findall(conversation.messages[-1].text)):
            yield f"{'yes' if label != 'goal' or right else 'no'} {label}\n"
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""


class _Computer:
    """Shows the screen of a case to the session, and carries out its steps."""

    def __init__(self, on: _Play) -> None:
        self.on, self.ended, self.sent = on, "", 0
        self.session: LiveSession | None = None
        self._zero = asyncio.get_running_loop().time()

    def _live(self) -> LiveSession:
        if self.session is None:
            raise RuntimeError("connect a session first")
        return self.session

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        """What the session sends."""
        if topic == m.ACTION:
            asyncio.get_running_loop().call_later(ACT_S, self._do, data)
        elif topic == m.SAY and not self.on.case.ends:
            self.ended = self.ended or "say"
        elif topic == m.TASK and data["state"] in ("done", "failed", "asking", "ignored"):
            self.ended = self.ended or {"done": "right"}.get(data["state"], data["state"])

    def _do(self, data: dict[str, Any]) -> None:
        target = data.get("target")
        action = m.Action(
            data["kind"], x=data.get("x"), y=data.get("y"), text=data.get("text"),
            keys=tuple(data["keys"]) if "keys" in data else None,
            target=m.Target(target["label"], target["role"]) if target else None,
        )  # fmt: skip
        self.on.do(action, self.on.states[data["frame"]])
        self._live().result(m.Result(1, data["id"], self.on.steps[-1].status, self.sent))

    def tick(self) -> None:
        """Lets the screen go on until now, and sends what has changed."""
        self.on.go_to(asyncio.get_running_loop().time() - self._zero)
        for shot in self.on.shots[self.sent :]:
            self.sent = shot.number
            picture = draw(self.on.case.app, shot.state)
            self._live().picture(Frame(shot.number, int(shot.at * 1000), 1, "image/png", picture))


async def play(
    case: Live, make: MakeLive, repeat: int = 0, options: Options | None = None
) -> tuple[str, LiveSession]:
    """Plays one case. Returns why it went wrong, which is empty if it did not, and the session."""
    on = _Play(case, repeat)
    computer = _Computer(on)
    model: ActionModel = make(case, on.states, repeat)
    runtime = DirectRuntime(computer.on_event)
    session = LiveSession(model, runtime, checker=Checker(_Truth(on)), options=options)
    computer.session = runtime.session = session
    session.view(m.View(1, m.LIVE))
    asked = False
    while on.now < case.seconds and not computer.ended and not on.careless:
        computer.tick()
        if not asked and on.now >= case.asked_at:
            asked = True
            session.control(m.Control(1, "asked", 1))
            session.typed(m.Typed(1, case.request, 1))
        await asyncio.sleep(TICK_S)
    runtime.close()
    if runtime.failures:
        raise runtime.failures[0]
    return _why(case, on, computer.ended), session
