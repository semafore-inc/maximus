"""How fast Maximus reacts and works: ``python -m bench.reaction``. Costs nothing.

The real session of the server plays windows that change at random moments, and everyday tasks. The model is a
made-up one that always knows what to do and takes a fixed time. So what is left is the time of the server and
of the waits on the computer, and nothing here says how good a real model is. Time is simulated.

- Reaction: from the change in the window until the right input was made.
- Step to step: from when one step shows until the input of the next one was made.
- Right steps a minute: right steps in finished tasks, from the request until the last of them.
"""

from __future__ import annotations

import argparse
import asyncio
import random
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.clock import Beat, both, steps_apart
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End
from maximus_server.models.making import sparing
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.runtime import QUICK_LOOKS, Options
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

from .device import _action
from .reaction_cases import SCENES, Scene, when
from .world import State, perform

TICK_S = 0.02
FEED_S = 0.1  #: The Mac app takes at most ten pictures a second, and only when something has changed.
SEND_S = 0.06  #: Until a picture is at the server.
ACT_S = 0.06  #: Until a step was carried out on the computer.
LIMIT_S = 60.0
ASKED_S = 0.5
WORKS = "\n".join([*(f"yes a{n}" for n in range(1, 60)), "yes goal"])

#: As the server is set for a model of one's own, for a hosted one, and for that as it was until 26 December.
SETTINGS: Mapping[str, Options] = {
    "own": Options(watch_quick=QUICK_LOOKS),
    "hosted": sparing(Options(watch_quick=QUICK_LOOKS)),
    "hosted before": sparing(Options()),
}


class Knows:
    """Sees in the state behind the newest picture what to do, after ``first`` seconds."""

    name = "knows"

    def __init__(self, scene: Scene, states: Mapping[int, State], first: float) -> None:
        self._scene, self._states, self._first = scene, states, first
        #: The prompt of the live view asks for what it waits for. Without that, the server does not watch.
        self._wait = f'wait "{scene.target or "the window"}"'
        self.asked = 0

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        is_check = conversation.messages[0].text == CHECK_PROMPT
        self.asked += not is_check
        await asyncio.sleep(self._first)
        shown = [
            p.number for message in conversation.messages for p in message.parts if isinstance(p, Picture)
        ]
        if is_check:
            yield WORKS
        else:
            text = self._scene.right(self._states[shown[-1]]) if shown else "wait"
            yield self._wait if text == "wait" else text
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""


@dataclass(frozen=True)
class Played:
    """One scene, once. Times are in milliseconds."""

    scene: str
    right: bool
    steps: int
    done: int  #: Steps that ran.
    questions: int
    reaction: float | None
    lasted: float  #: From the request until the last step.
    apart: tuple[float, ...]
    beats: tuple[Beat, ...]


class Window:
    """The computer: it shows the window, sends a picture when that has changed, and carries out steps."""

    def __init__(self, scene: Scene, at: float) -> None:
        self.scene = scene
        self.state: State = {"t": 0.0, "at": at}
        self.states: dict[int, State] = {}
        self.runtime = DirectRuntime(self._on_event)
        self.session: LiveSession | None = None
        self.over = False
        self._last = -1.0
        self._steps: tuple[tuple[str, m.Action], ...] = ()  # sent, and not carried out yet

    async def play(self) -> None:
        """Asks, and lets time pass until the request is over."""
        loop, live = asyncio.get_running_loop(), self._live()
        zero = loop.time()
        live.view(m.View(1, m.LIVE))
        asked = False
        while (now := loop.time() - zero) < LIMIT_S and not self.over:
            self.state = {**self.state, "t": round(now, 3)}
            self._look(now)
            if now >= ASKED_S and not asked:
                asked = True
                live.control(m.Control(1, "asked", 1))  # as the app does, for typed words too
                live.typed(m.Typed(1, self.scene.request))
            await asyncio.sleep(TICK_S)

    def _look(self, now: float) -> None:
        view = self.scene.app.view
        if self.states and (
            now - self._last < FEED_S or view(self.state) == view(self.states[len(self.states)])
        ):
            return
        self._last = now
        number = len(self.states) + 1
        self.states[number] = self.state
        data = f"{number} {view(self.state)!r}".encode()
        frame = Frame(number, int(now * 1000), 1, "image/png", data)
        asyncio.get_running_loop().call_later(SEND_S, self._live().picture, frame)

    def _on_event(self, topic: str, data: dict[str, Any]) -> None:
        loop = asyncio.get_running_loop()
        if topic == m.ACTION:
            self._steps = (*self._steps, (data["id"], _action(data)))
            loop.call_later(ACT_S, self._perform_next)
        elif topic == m.TASK and data["state"] in ("done", "failed", "asking"):
            self.over = True

    def _perform_next(self) -> None:
        """In the order in which they came, as the Mac does. Timers for the same moment do not keep it."""
        (name, action), self._steps = self._steps[0], self._steps[1:]
        self.state, status = perform(self.scene.app, self.state, action)
        self._live().result(m.Result(1, name, status, max(self.states, default=None)))

    def _live(self) -> LiveSession:
        if self.session is None:
            raise RuntimeError("connect a session first")
        return self.session

    @property
    def beats(self) -> tuple[Beat, ...]:
        """The steps, with their times."""
        return self._live().beats

    def changed_at(self) -> float | None:
        """When what has to be used came up, in seconds."""
        shown = (s for s in self.states.values() if self._can_use(s))
        return next((s["t"] for s in shown), None)

    def _can_use(self, state: State) -> bool:
        return any(i.label == self.scene.target for i in self.scene.app.view(state))


async def play(scene: Scene, at: float, first: float, options: Options) -> Played:
    """One scene. ``at`` is when the window changes, ``first`` how long the model takes."""
    window = Window(scene, at)
    model = Knows(scene, window.states, first)
    session = LiveSession(model, window.runtime, checker=Checker(model), options=options)
    window.session = window.runtime.session = session
    try:
        await window.play()
    finally:
        window.runtime.close()
        await asyncio.sleep(0)
    if window.runtime.failures:
        raise window.runtime.failures[0]
    return _judge(window, model)


def _judge(window: Window, model: Knows) -> Played:
    scene, end, beats = window.scene, window.state, window.beats
    began = window.changed_at()
    hit = when(end, scene.target) if scene.changes else None
    last = max((t for _, t in end.get("did", ())), default=ASKED_S)
    return Played(
        scene=scene.name,
        right=scene.goal(end),
        steps=len(beats),
        done=sum(b.status == "done" for b in beats),
        questions=model.asked,
        reaction=None if hit is None or began is None else (hit - began) * 1000,
        lasted=(last - ASKED_S) * 1000,
        apart=tuple(steps_apart(beats)),
        beats=beats,
    )


def many(
    scenes: Sequence[Scene], repeats: int, first: float, options: Options, seed: int = 1
) -> list[Played]:
    """Each scene ``repeats`` times, with other moments each time. The same ``seed`` gives the same ones."""
    chance = random.Random(seed)
    return [
        run_virtual(play(scene, round(chance.uniform(0.6, 6.0), 2), first, options))
        for scene in scenes
        for _ in range(repeats)
    ]


def table(rows: Sequence[Played]) -> str:
    """One line for each scene, and one for all."""
    head = "| Scene | Right | Steps that ran | Questions a step | Reaction | Step to step | Right a minute |"
    names = list(dict.fromkeys(r.scene for r in rows))
    lines = [_line(name, [r for r in rows if r.scene == name]) for name in names]
    return "\n".join([head, "|---|---:|---:|---:|---:|---:|---:|", *lines, _line("all", rows)])


def _line(name: str, rows: Sequence[Played]) -> str:
    reactions = [r.reaction for r in rows if r.reaction is not None]
    apart = [t for r in rows for t in r.apart]
    good = [r for r in rows if r.right]
    minutes = sum(r.lasted for r in rows) / 60_000
    steps, ran = sum(r.steps for r in rows), sum(r.done for r in rows)
    cells = (
        name,
        f"{len(good)} of {len(rows)}",
        f"{ran} of {steps}",
        f"{sum(r.questions for r in rows) / max(1, ran):.1f}",
        both(reactions) if reactions else "-",
        both(apart) if apart else "-",
        f"{sum(r.done for r in good) / minutes:.0f}" if minutes else "-",
    )
    return f"| {' | '.join(cells)} |"


def main(arguments: Sequence[str] | None = None) -> int:
    """See the top of this file."""
    parser = argparse.ArgumentParser(prog="python -m bench.reaction")
    parser.add_argument("--first", type=float, action="append", help="seconds that the model takes")
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--settings", choices=SETTINGS, action="append")
    args = parser.parse_args(arguments)
    for name in args.settings or SETTINGS:
        for first in args.first or (0.0, 0.6, 1.24):
            print(f"\n{name}, the model takes {first * 1000:.0f} ms\n")
            print(table(many(SCENES, args.repeats, first, SETTINGS[name])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
