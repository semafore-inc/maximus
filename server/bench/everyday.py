"""Ordinary tasks in which a step comes more than once, or keys belong together: ``python -m bench.everyday``.

Nothing is in the way here. The model is made up and always right: it reads from the newest picture how far
the task is, and writes the steps that come next. So every step that goes out twice, or never, and every
question too many is the server's. It knows nothing but the pictures, so it does write a step again if it is
asked too early.

``--clock`` lets something else move on the screen all the time, and ``--slow`` gives every program more time
until it shows a step.

The clock jumps ahead, so this takes seconds, costs nothing and gives the same numbers every time.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.conversation import Conversation, Picture
from maximus_server.lines import parse_line
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.runtime import Options
from maximus_server.seeing import Area, Frame
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

FIRST_S = 0.6  #: Until a hosted model begins to answer.
ACT_S = 0.1  #: How long the computer takes for a step.
SHOW_S = 0.15  #: How long the screen takes to change and be sent.
LIMIT_S = 120.0
LIMIT_STEPS = 1000  #: More than any task has: a step too many never shows as done.
CLOCK = (960, 0, 30, 10)  #: Where a clock stands in the menu bar.
TICK_S = 0.4  #: How often it moves. A clock, a caret and a film together do so at least that often.


@dataclass(frozen=True)
class Task:
    """What is to be done. Each group is written in one answer, since it needs no new picture in between."""

    kind: str
    words: str
    groups: tuple[tuple[str, ...], ...]
    slow: float = 0.0  #: Seconds more until the screen shows a step.
    serious: frozenset[str] = frozenset()  #: The lines that cannot be taken back.

    @property
    def lines(self) -> tuple[str, ...]:
        """All steps in order."""
        return tuple(line for group in self.groups for line in group)


def _each(*lines: str) -> tuple[tuple[str, ...], ...]:
    return tuple((line,) for line in lines)


TASKS = (
    Task(
        "three buttons of one name",
        "remove these three items",
        (tuple(f'click 900 {y} button "Remove"' for y in (200, 400, 600)),),
    ),
    Task(
        "the first of a list, three times",
        "remove the first three items",
        _each(*['click 900 200 button "Remove"'] * 3),
    ),
    Task("counter", "five more of them", _each(*['click 700 300 button "+"'] * 5)),
    Task(
        "checkboxes",
        "tick all five",
        (tuple(f'click 100 {y} checkbox "Done"' for y in (200, 300, 400, 500, 600)),),
    ),
    Task("undo", "undo the last five changes", (("key cmd+z",) * 5,)),
    Task("undo, one at a time", "undo until the title is back", _each(*["key cmd+z"] * 5)),
    Task(
        "form",
        "one adult, one child, one bag",
        tuple(
            (f'click 500 {y} field "{name}"', f'type field "{name}" "1"')
            for y, name in ((200, "Adults"), (300, "Children"), (400, "Bags"))
        ),
    ),
    Task(
        "form with keys",
        "fill in the three fields with 1",
        (('click 500 200 field "Adults"', *("key 1", "key tab") * 3),),
    ),
    Task(
        "menu in another language",
        "füge zwei Seiten ein",
        _each(*['click 200 12 menu "Einfügen"', 'click 220 80 menu_item "Neue Seite"'] * 2),
    ),
    Task(
        "selecting with keys",
        "replace the second line with Hello",
        (
            (
                'click 300 300 text "Dear Mina"',
                "key cmd+right",
                "key cmd+shift+left",
                'type field "Letter" "Hello"',
            ),
        ),
    ),
    Task(
        "moving and selecting",
        "make the last word bold",
        (('click 300 300 text "Title"', "key end", "key alt+shift+left", "key cmd+b"),),
    ),
    Task("pages in another language", "vier Seiten weiter", _each(*['click 900 500 button "Weiter"'] * 4)),
    Task("slow program", "add three rows", _each(*['click 100 900 button "Add row"'] * 3), slow=1.5),
    Task(
        "three messages",
        "answer yes to all three",
        tuple(
            (f'click 200 {y} row "Chat {n}"', 'type field "Message" "Yes"', "key enter")
            for n, y in enumerate((200, 300, 400))
        ),
        serious=frozenset({"key enter"}),
    ),
    Task(
        "paste three times",
        "paste it into all three cells",
        tuple((f'click {x} 300 cell "Empty"', "key cmd+v") for x in (200, 400, 600)),
    ),
)


@dataclass
class _Computer:
    """Carries out the steps. Only the next right one brings the task on, anything else is one too many."""

    task: Task
    session: LiveSession | None = None
    done: int = 0
    wrong: int = 0
    free: float = 0.0  #: When it is done with all steps that it has.
    shown: int = 0
    looks: dict[int, int] = field(default_factory=dict)  #: How many steps each picture shows.
    after: dict[str, int] = field(default_factory=dict)  #: How far the task was once a step had run.
    ended: str = ""
    areas: bool = True  #: Whether the device says which part of a picture is new, as the Mac app does.
    says: bool = True  #: Whether its results say which steps are serious. An older app does not.
    ticks: int = 0
    changes: list[Area] = field(default_factory=list)
    over: asyncio.Event = field(default_factory=asyncio.Event)

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        if topic == m.TASK and data["state"] in ("done", "failed", "asking"):
            self.ended = data["state"]
            self.over.set()
        elif topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            loop = asyncio.get_running_loop()
            self.free = max(self.free, loop.time()) + ACT_S  # one after the other
            loop.call_at(self.free, self._do, data)

    def _do(self, data: dict[str, Any]) -> None:
        lines = self.task.lines
        right = self.done < len(lines) and _is(data, lines[self.done])
        self.done, self.wrong = self.done + right, self.wrong + (not right)
        self.after[m.Ids.short(data["id"])] = self.done if right else LIMIT_STEPS
        if self.session is not None:
            serious = any(_is(data, line) for line in self.task.serious) if self.says else None
            self.session.result(m.Result(self.session.epoch, data["id"], "done", self.shown, serious=serious))
        asyncio.get_running_loop().call_later(SHOW_S + self.task.slow, self.show, self.done)

    def show(self, done: int = 0) -> None:
        """The screen shows the first ``done`` steps now."""
        place = parse_line(self.task.lines[done - 1]).action if done else None
        x, y = (place.x, place.y) if place is not None else (None, None)
        self._send(done, (max(0, (x or 500) - 60), max(0, (y or 500) - 20), 300, 200))

    async def tick(self) -> None:
        """A clock moves on, whatever else happens."""
        while True:
            await asyncio.sleep(TICK_S)
            self.ticks += 1
            self._send(self.looks[self.shown], CLOCK)

    def _send(self, done: int, changed: tuple[int, int, int, int]) -> None:
        if self.session is None:
            return
        self.shown += 1
        self.looks[self.shown] = done
        at = int(asyncio.get_running_loop().time() * 1000)
        self.changes.append(Area(*changed, self.shown))
        data = b"%d at %d" % (done, self.ticks)
        self.session.picture(
            Frame(self.shown, at, 1, "image/png", data, tuple(self.changes) if self.areas else None)
        )


def _is(data: dict[str, Any], line: str) -> bool:
    action = parse_line(line).action
    if action is None or data["kind"] != action.kind:
        return False
    keys = tuple(data["keys"]) if "keys" in data else None
    return (data.get("x"), data.get("y"), data.get("text"), keys) == (
        action.x,
        action.y,
        action.text,
        action.keys,
    )


class _Knows:
    """A model that reads from the picture how far the task is, and writes the rest of that group."""

    def __init__(self, task: Task, looks: dict[int, int], after: dict[str, int]) -> None:
        self.name = "made up"
        self._task, self._looks, self._after = task, looks, after
        self.asked = self.checks = 0

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        checks = conversation.messages[0].text == CHECK_PROMPT
        self.asked, self.checks = self.asked + (not checks), self.checks + checks
        await asyncio.sleep(FIRST_S)
        yield self._check(conversation) if checks else self._act(conversation)
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""

    def _act(self, conversation: Conversation) -> str:
        seen = [p.number for one in conversation.messages for p in one.parts if isinstance(p, Picture)]
        done = self._looks[seen[-1]] if seen else 0
        for group in self._task.groups:
            if done < len(group):
                return "\n".join(group[done:])
            done -= len(group)
        return "done"

    def _check(self, conversation: Conversation) -> str:
        _, after = [p for p in conversation.messages[1].parts if isinstance(p, Picture)][:2]
        far = self._looks[after.number]
        whole = far >= len(self._task.lines)
        labels = [line[4:] for line in conversation.messages[-1].text.splitlines() if line.startswith("___ ")]
        goal = "yes goal" if whole else "no goal"
        return "\n".join(
            goal if one == "goal" else f"{'yes' if self._after[one] <= far else 'unsure'} {one}"
            for one in labels
        )


@dataclass(frozen=True)
class Went:
    """How one task went."""

    kind: str
    right: int  #: Steps that brought the task on.
    needed: int
    wrong: int  #: Steps too many.
    questions: int  #: To the model, without checks.
    checks: int
    seconds: float
    ended: str

    @property
    def finished(self) -> bool:
        """Whether all of it was done, nothing else, and the server said so."""
        return self.right == self.needed and not self.wrong and self.ended == "done"


async def play(task: Task, *, clock: bool = False, areas: bool = True, says: bool = True) -> Went:
    """One task, typed, on a screen that shows how far it is."""
    computer = _Computer(task, areas=areas, says=says)
    model = _Knows(task, computer.looks, computer.after)
    runtime = DirectRuntime(computer.on_event)
    session = LiveSession(model, runtime, checker=Checker(model), options=Options())
    runtime.session = computer.session = session
    computer.show()
    ticking = asyncio.ensure_future(computer.tick()) if clock else None
    began = asyncio.get_running_loop().time()
    session.typed(m.Typed(session.epoch, task.words))
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(computer.over.wait(), LIMIT_S)
    took = asyncio.get_running_loop().time() - began
    if ticking is not None:
        ticking.cancel()
    runtime.close()
    return Went(
        task.kind,
        computer.done,
        len(task.lines),
        computer.wrong,
        model.asked,
        model.checks,
        round(took, 1),
        computer.ended,
    )


def table(all_went: Sequence[Went]) -> str:
    """One line for each task, and one for all."""
    head = "| Task | Right steps | Too many | Questions | Checks | Seconds | End |\n"
    head += "|---|---:|---:|---:|---:|---:|---|"
    lines = [
        f"| {w.kind} | {w.right} of {w.needed} | {w.wrong} | {w.questions} | {w.checks} "
        f"| {w.seconds} | {w.ended} |"
        for w in all_went
    ]
    finished = sum(w.finished for w in all_went)
    total = (
        f"| **all: {finished} of {len(all_went)} finished** | {sum(w.right for w in all_went)} of "
        f"{sum(w.needed for w in all_went)} | {sum(w.wrong for w in all_went)} | "
        f"{sum(w.questions for w in all_went)} | {sum(w.checks for w in all_went)} | "
        f"{sum(w.seconds for w in all_went):.1f} | |"
    )
    return "\n".join([head, *lines, total])


def main(argv: Sequence[str] | None = None) -> None:
    """Prints the table."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument(
        "--clock", action="store_true", help="something else moves on the screen all the time"
    )
    parser.add_argument("--slow", type=float, default=0.0, help="seconds more until the screen shows a step")
    parser.add_argument("--no-areas", action="store_true", help="the device does not say what part is new")
    parser.add_argument("--older-app", action="store_true", help="the results do not say what is serious")
    args = parser.parse_args(argv)
    tasks = [replace(task, slow=task.slow + args.slow) for task in TASKS]
    device = {"clock": args.clock, "areas": not args.no_areas, "says": not args.older_app}
    print(table([run_virtual(play(task, **device)) for task in tasks]))


if __name__ == "__main__":
    main()
