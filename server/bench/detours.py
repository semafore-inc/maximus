"""What the server makes of steps that miss, over everyday tasks of many kinds: ``python -m bench.detours``.

Each task has one obstacle: another control is at the place, or a click does nothing. There is always another
way. The model is made up and knows all the ways. So this says nothing about a real model. It shows how soon
the server gets a model off a way that leads nowhere, and that it leaves alone what is right.

The clock jumps ahead, so this takes seconds, costs nothing and gives the same numbers every time.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from collections.abc import AsyncGenerator, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.conversation import Conversation, Picture
from maximus_server.lines import parse_line
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT, quoted
from maximus_server.runtime import Options
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

FIRST_S = 0.6  #: Until a hosted model begins to answer. See ``bench/reaction.py`` on the branch for speed.
ACT_S = 0.1  #: How long the computer takes for a step.
SHOW_S = 0.15  #: How long the screen takes to change and be sent.
LIMIT_S = 240.0
GIVES_IN = 6  #: So often an insistent model writes a step that leads nowhere, before it tries another way.
AFRESH = "look at the request afresh"
#: One of these in a note, and a model that listens takes another way.
_LED_NOWHERE = re.compile("nothing was done|not sent|did not work|changed nothing|looks the same as before")


@dataclass(frozen=True)
class Way:
    """One step, and what comes of it. ``there`` is the control that is really at that place."""

    line: str
    works: bool = True
    there: m.Target | None = None
    slow: float = 0.0  #: Seconds until the screen shows it.
    shows: bool = True  #: Copying works and changes nothing on the screen.


@dataclass(frozen=True)
class Task:
    """What is to be done: one stage after the other, with the ways that a model would try for each."""

    kind: str
    words: str
    stages: tuple[tuple[Way, ...], ...]


def _wrong(line: str, label: str, role: str) -> Way:
    return Way(line, works=False, there=m.Target(label, role))


def _dead(line: str) -> Way:
    return Way(line, works=False)


#: With an obstacle each.
TASKS = (
    Task(
        "form",
        "put Vera into the form and save it",
        (
            (Way('click 300 200 field "Name"'),),
            (Way('type field "Name" "Vera"'),),
            (_dead('click 800 900 button "Save"'), Way("key cmd+s")),
        ),
    ),
    Task(
        "menu",
        "show the ruler",
        (
            (_wrong('click 210 12 menu "View"', "Window", "menu_item"), Way('click 170 12 menu "View"')),
            (Way('click 180 90 menu_item "Show ruler"'),),
        ),
    ),
    Task(
        "table",
        "change the second price to 12",
        (
            (_dead('click 500 340 cell "9"'), Way('double 500 340 cell "9"')),
            (Way('type field "9" "12"'),),
        ),
    ),
    Task(
        "settings",
        "turn the grid on",
        (
            (Way('click 120 300 tab "View"'),),
            (_dead('click 300 420 text "Grid"'), Way('click 700 420 switch "Grid"')),
        ),
    ),
    Task(
        "scrolling",
        "open the invoice from May",
        (
            (
                _wrong('click 400 950 row "May"', "April", "row"),
                Way("scroll 400 700 0 600"),
            ),
            (Way('double 400 600 row "May"'),),
        ),
    ),
    Task(
        "dragging",
        "make it louder",
        ((_dead('drag 300 500 600 500 slider "Volume"'), Way("key right")),),
    ),
    Task(
        "windows",
        "close the calculator",
        (
            (
                _wrong('click 120 80 button "Close"', "Notes", "window"),
                Way('open "Calculator"'),
            ),
            (Way("key cmd+w"),),
        ),
    ),
    Task(
        "web page",
        "open the opening hours",
        (
            (
                _wrong('click 500 800 link "Opening hours"', "We use cookies", "dialog"),
                Way('click 700 850 button "Only necessary"'),
            ),
            (Way('click 500 800 link "Opening hours"'),),
        ),
    ),
    Task(
        "files",
        "rename the letter to Draft",
        (
            (_dead('right 400 300 file "Letter"'), Way('click 400 300 file "Letter"')),
            (Way("key enter"),),
            (Way('type field "Letter" "Draft"'),),
        ),
    ),
    Task(
        "message",
        "write to Mina that I am on my way",
        (
            (
                _wrong('click 600 930 field "Edit message"', "Type a message", "field"),
                Way('click 600 930 field "Type a message"'),
            ),
            (Way('type field "Type a message" "I am on my way"'),),
        ),
    ),
)

#: Longer ones, with three obstacles each.
LONG = (
    Task(
        "a long form",
        "enter Vera from Lyon and save it",
        (
            (_dead('click 100 200 text "Name"'), Way('click 300 200 field "Name"')),
            (Way('type field "Name" "Vera"'),),
            (_wrong('click 300 300 field "Town"', "Country", "field"), Way('click 300 400 field "Town"')),
            (Way('type field "Town" "Lyon"'),),
            (_dead('click 800 900 button "Save"'), Way("key cmd+s")),
        ),
    ),
    Task(
        "a table and its chart",
        "sort by price and show it as a line chart",
        (
            (_dead('click 500 100 cell "Price"'), Way('right 500 100 cell "Price"')),
            (Way('click 520 160 menu_item "Sort"'),),
            (_wrong('click 300 12 menu "Insert"', "Format", "menu"), Way('click 260 12 menu "Insert"')),
            (Way('click 280 80 menu_item "Chart"'),),
            (_dead('drag 700 300 700 500 slider "Kind"'), Way('click 800 300 button "Line"')),
        ),
    ),
    Task(
        "settings in two windows",
        "make the text larger here and in the reader",
        (
            (_wrong('click 60 300 tab "Text"', "Colours", "tab"), Way("scroll 60 500 0 400")),
            (Way('click 60 500 tab "Text"'),),
            (_dead('click 500 300 text "Size"'), Way('click 700 300 button "Larger"')),
            (Way('open "Reader"'),),
            (_dead('click 900 20 text "Aa"'), Way("key cmd+plus")),
        ),
    ),
)

#: What the model sees leads it astray again and again. It finds the way once it looks at the whole anew.
LOST = (
    Task(
        "an unknown program",
        "add a page",
        (
            (
                *(
                    way
                    for n in range(1, 5)
                    for way in (
                        _wrong(f'click {100 * n} 40 button "Add {n}"', f"Tool {n}", "button"),
                        _dead(f'click {100 * n} 300 text "Page {n}"'),
                    )
                ),
                Way("key cmd+shift+n"),
            ),
        ),
    ),
    Task(
        "a crowded page",
        "show the prices",
        ((*(_dead(f'click 500 {100 * n} text "Prices {n}"') for n in range(1, 9)), Way("key end")),),
    ),
)

#: Nothing is in the way here. Whatever the server adds must cost them nothing.
SMOOTH = (
    Task("three pages on", "go on three pages", ((Way('click 900 500 button "Next"'),),) * 3),
    Task(
        "a slow program",
        "export the picture",
        ((Way('click 100 100 menu_item "Export"', slow=1.8),), (Way('click 500 500 button "Save"'),)),
    ),
    Task(
        "steps that do not show",
        "write Vera in the field, save it and go to the notes",
        (
            (Way('click 300 200 field "Name"', shows=False),),
            (Way('type field "Name" "Vera"'),),
            (Way("key cmd+s", shows=False),),
            (Way('open "Notes"'),),
        ),
    ),
    Task(
        "copy and paste",
        "copy the title into the notes",
        (
            (Way("key cmd+a"),),
            (Way("key cmd+c", shows=False),),
            (Way('click 700 300 field "Notes"'),),
            (Way("key cmd+v"),),
        ),
    ),
)


@dataclass
class _Computer:
    """Carries out steps and says what became of them, as the app and the core do."""

    task: Task
    session: LiveSession | None = None
    stage: int = 0
    shown: int = 0
    looks: dict[int, int] = field(default_factory=dict)  #: The stage in each picture.
    useless: int = 0
    states: list[str] = field(default_factory=list)
    over: asyncio.Event = field(default_factory=asyncio.Event)  #: It ended, or the person was asked.

    def on_event(self, topic: str, data: dict[str, Any]) -> None:
        if topic == m.TASK:
            self.states.append(data["state"])
            if data["state"] in ("done", "failed", "asking"):
                self.over.set()
        elif topic == m.ACTION:
            asyncio.get_running_loop().call_later(ACT_S, self._do, data)

    def _do(self, data: dict[str, Any]) -> None:
        way, named = self._way(data), m.Target(**data["target"]) if "target" in data else None
        loop = asyncio.get_running_loop()
        real = parse_line(way.line).action if way is not None else None
        fits = real is not None and (named is None or real.target == named)
        if way is None or real is None or not way.works or not fits:
            self.useless += 1
            # A name that is not the one of the control is refused, also where a click would do nothing.
            there = m.Target("", "group") if real is None or way is None else way.there
            self._end(data["id"], there or (real.target if real is not None and not fits else None))
            loop.call_later(SHOW_S, self.show)
            return
        self._end(data["id"], None)
        self.stage += 1
        loop.call_later(SHOW_S + way.slow, self.show)

    def _end(self, name: str, there: m.Target | None) -> None:
        status, reason = ("stale", "target_changed") if there is not None else ("done", None)
        if self.session is not None:
            self.session.result(m.Result(self.session.epoch, name, status, self.shown, reason, there))

    def _way(self, data: dict[str, Any]) -> Way | None:
        """The way that a step takes. One at the same place with a name of its own is the wrong one."""
        ways = self.task.stages[self.stage] if self.stage < len(self.task.stages) else ()
        here = [way for way in ways if _place(way.line) == _place_of(data)]
        label = quoted(data.get("target", {}).get("label", ""))
        return next((way for way in here if label in way.line), here[0] if here else None)

    def show(self) -> None:
        """Sends what the screen looks like. A step that does nothing leaves it as it was."""
        if self.session is None:
            return
        self.shown += 1
        self.looks[self.shown] = self.stage
        done = sum(ways[-1].shows for ways in self.task.stages[: self.stage])
        at = int(asyncio.get_running_loop().time() * 1000)
        self.session.picture(Frame(self.shown, at, 1, "image/png", b"%d" % done))


def _place(line: str) -> tuple[str, ...]:
    """What kind of step it is, and where or with what, without the name."""
    verb, *rest = (line if line.startswith("open") else re.sub(r'"[^"]*"', "", line, count=1)).split()
    kind = {"double": "double_click", "right": "right_click", "open": "open_app"}.get(verb, verb)
    if kind == "type":
        return (kind,)
    return (kind, *(part for part in rest if part.lstrip("-").isdigit() or kind in ("key", "open_app")))


def _place_of(data: dict[str, Any]) -> tuple[str, ...]:
    if data["kind"] == "type":
        return ("type",)
    if data["kind"] == "key":
        return ("key", "+".join(data["keys"]))
    if data["kind"] == "open_app":
        return ("open_app", quoted(data["app"]))
    return (data["kind"], *(str(data[k]) for k in ("x", "y", "x2", "y2", "dx", "dy") if k in data))


@dataclass(frozen=True)
class Habit:
    """How soon the made-up model takes another way."""

    name: str
    listens: bool  #: Whether one line about its step is enough.
    renames: bool = False  #: Writes another name for the same place each time.


HABITS = (Habit("listens", True), Habit("insists", False), Habit("insists, new names", False, True))


class _Knows:
    """A model that sees which stage is on the screen, and tries its ways one after the other."""

    def __init__(self, task: Task, habit: Habit, looks: dict[int, int]) -> None:
        self.name = "made up"
        self._task, self._habit, self._looks = task, habit, looks
        self._tried: dict[int, int] = {}  #: Which way it is on, for each stage.
        self._wrote: dict[tuple[int, int], int] = {}
        self._last: str = ""
        self._silent: int = 0  #: Stages behind it that no picture shows.
        self.asked = 0

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        checks = conversation.messages[0].text == CHECK_PROMPT
        if not checks:
            self.asked += 1
        await asyncio.sleep(FIRST_S)
        yield self._check(conversation) if checks else self._act(conversation)
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""

    def _stage(self, conversation: Conversation) -> int:
        seen = [p.number for one in conversation.messages for p in one.parts if isinstance(p, Picture)]
        return self._looks[seen[-1]] if seen else 0

    def _act(self, conversation: Conversation) -> str:
        stage, news = self._stage(conversation), conversation.messages[-1].text
        if stage >= len(self._task.stages):
            return "done"
        ways = self._task.stages[stage]
        at = self._tried.get(stage, 0)
        wrote = self._wrote.get((stage, at), 0)
        told = self._habit.listens and wrote and not ways[at].works and bool(_LED_NOWHERE.search(news))
        if wrote and AFRESH in news:
            at, wrote = len(ways) - 1, 0  # it looks at the whole, and not at the last step
        elif at + 1 < len(ways) and (told or wrote >= GIVES_IN):
            at, wrote = at + 1, 0
        elif wrote and ways[at].works and not (self._habit.listens and "not sent" in news):
            return "wait"  # it is on its way
        self._tried[stage], self._wrote[stage, at] = at, wrote + 1
        self._last = ways[at].line
        if self._habit.renames and wrote and not ways[at].works:
            self._last = re.sub(r'"([^"]*)"', rf'"\1 {wrote + 1}"', self._last, count=1)
        return self._last

    def _check(self, conversation: Conversation) -> str:
        # After these two there may be one more, of an app that was left.
        before, after = [p for p in conversation.messages[1].parts if isinstance(p, Picture)][:2]
        moved = "yes" if before.data != after.data else "unsure"
        whole = self._looks[after.number] >= len(self._task.stages)
        labels = [line[4:] for line in conversation.messages[-1].text.splitlines() if line.startswith("___ ")]
        goal = "yes goal" if whole else "no goal"
        return "\n".join(goal if one == "goal" else f"{moved} {one}" for one in labels)


@dataclass(frozen=True)
class Went:
    """How one task went."""

    kind: str
    habit: str
    done: bool
    asked_person: bool
    useless: int  #: Steps that went to the computer and led nowhere.
    questions: int  #: To the model, without checks.
    seconds: float


async def play(task: Task, habit: Habit, options: Options | None = None) -> Went:
    """One task in a session of its own."""
    computer = _Computer(task)
    model = _Knows(task, habit, computer.looks)
    runtime = DirectRuntime(computer.on_event)
    session = LiveSession(model, runtime, checker=Checker(model), options=options)
    runtime.session = computer.session = session
    loop = asyncio.get_running_loop()
    computer.show()
    session.control(m.Control(session.epoch, "asked", 1))
    session.typed(m.Typed(session.epoch, task.words, 1))
    began = loop.time()
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(LIMIT_S):
            await computer.over.wait()
    took = loop.time() - began
    runtime.close()
    await asyncio.sleep(0)
    if runtime.failures:
        raise runtime.failures[0]
    whole = computer.stage >= len(task.stages) and computer.states[-1] == "done"
    asked = "asking" in computer.states
    return Went(task.kind, habit.name, whole, asked, computer.useless, model.asked, round(took, 1))


def play_all(tasks: Iterable[Task], habits: Sequence[Habit] = HABITS) -> list[Went]:
    """Every task with every habit."""
    return [run_virtual(play(task, habit)) for task in tasks for habit in habits]


def table(went: Sequence[Went]) -> str:
    """One line for each habit, and one for the tasks without an obstacle."""
    lines = [
        "| The model | Finished | Asked the person | Useless steps | Questions to the model | Seconds each |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for habit in dict.fromkeys(one.habit for one in went):
        mine = [one for one in went if one.habit == habit]
        each = sum(one.seconds for one in mine) / len(mine)
        lines.append(
            f"| {habit} | {sum(o.done for o in mine)} of {len(mine)} | {sum(o.asked_person for o in mine)} | "
            f"{sum(o.useless for o in mine)} | {sum(o.questions for o in mine)} | {each:.1f} |"
        )
    return "\n".join(lines)


def main() -> None:
    """Prints a table for each group, and one line for each task."""
    went = []
    for title, tasks, habits in (
        ("Ten kinds of tasks with an obstacle each", TASKS, HABITS),
        ("Three long tasks with three obstacles each", LONG, HABITS),
        ("Two tasks in which the model gets lost", LOST, HABITS[:1]),
        ("Four tasks without an obstacle", SMOOTH, HABITS[:1]),
    ):
        played = play_all(tasks, habits)
        went += played
        print(f"{title}:\n{table(played)}\n")
    for one in went:
        print(json.dumps(one.__dict__))


if __name__ == "__main__":
    main()
