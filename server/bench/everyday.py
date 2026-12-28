"""Ordinary tasks in which a step comes more than once, or keys belong together: ``python -m bench.everyday``.

Nothing is in the way here. The model is made up and always right: it reads from the newest picture how far
the task is, and writes the steps that come next. So every step that goes out twice, or never, and every
question too many is the server's. It knows nothing but the pictures, so it does write a step again if it is
asked too early.

The device sends the names of the controls, and the model writes their references, as a real one is told to.
``--no-names`` is a device that sends none: then the model writes places and names.
It begins its first answer with ``mode do``, as the prompt asks. With ``--no-modes`` it forgets that: then a
request whose words do not say that it is to be done, as in another language, costs one more question.

``--clock`` lets something else move on the screen all the time, and ``--slow`` gives every program more time
until it shows a step.

``--controls`` has the device say what the Mac app does: which control each step hit, and the controls that a
picture shows, once the screen has stood still for a moment. Only with them can the server settle a step
without a question. ``--reads`` adds what no device sends yet: what it read right before and after a step.

``--loop thin`` plays them on the loop in ``maximus_server/thin/``. Its reviewer is made up and always right.

The clock jumps ahead, so this takes seconds, costs nothing and gives the same numbers every time.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.controls import Control
from maximus_server.conversation import Conversation, Picture
from maximus_server.device_facts import Reading
from maximus_server.lines import parse_line
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.runtime import Options
from maximus_server.seeing import Area, Frame
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual
from maximus_server.thin.reviewing import Judged, Look, Review
from maximus_server.thin.session import ThinSession

from .short import in_short, newest, targets

FIRST_S = 0.6  #: Until a hosted model begins to answer.
ACT_S = 0.1  #: How long the computer takes for a step.
SHOW_S = 0.15  #: How long the screen takes to change and be sent.
LIMIT_S = 120.0
LIMIT_STEPS = 1000  #: More than any task has: a step too many never shows as done.
CLOCK = (960, 0, 30, 10)  #: Where a clock stands in the menu bar.
LIST_S = 0.35  #: How long the screen stands still before its controls are listed, with the way here.
TICK_S = 0.4  #: How often it moves. A clock, a caret and a film together do so at least that often.


@dataclass(frozen=True)
class Task:
    """What is to be done. Each group is written in one answer, since it needs no new picture in between."""

    kind: str
    words: str
    groups: tuple[tuple[str, ...], ...]
    slow: float = 0.0  #: Seconds more until the screen shows a step.
    serious: frozenset[str] = frozenset()  #: The lines that cannot be taken back.
    #: What is on the screen after so many steps, besides the controls that the steps are for.
    screen: Callable[[int], tuple[Control, ...]] = lambda done: ()

    @property
    def lines(self) -> tuple[str, ...]:
        """All steps in order."""
        return tuple(line for group in self.groups for line in group)


def _menu(done: int) -> tuple[Control, ...]:
    """The menu is open after every other step."""
    return (Control("Neue Seite", "menu item", 220, 80), Control("Neuer Text", "menu item", 220, 100)) * (
        done % 2
    )


def _rows(done: int) -> tuple[Control, ...]:
    return tuple(Control(f"Row {n + 1}", "row", 400, 200 + 50 * n) for n in range(2 + done))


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
        _each(*['click 200 12 menu_bar_item "Einfügen"', 'click 220 80 menu_item "Neue Seite"'] * 2),
        screen=_menu,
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
    Task(
        "slow program",
        "add three rows",
        _each(*['click 100 900 button "Add row"'] * 3),
        slow=1.5,
        screen=_rows,
    ),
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
    session: LiveSession | ThinSession | None = None
    done: int = 0
    wrong: int = 0
    free: float = 0.0  #: When it is done with all steps that it has.
    shown: int = 0
    looks: dict[int, int] = field(default_factory=dict)  #: How many steps each picture shows.
    after: dict[str, int] = field(default_factory=dict)  #: How far the task was once a step had run.
    ended: str = ""
    areas: bool = True  #: Whether the device says which part of a picture is new, as the Mac app does.
    says: bool = True  #: Whether its results say which steps are serious. An older app does not.
    lists: bool = False  #: Whether it says what a step hit, and which controls a picture shows.
    reads: bool = False  #: Whether it says what it read right before and after a step.
    focus: m.Target | None = None  #: What has the keyboard, if not the document.
    names: bool = True  #: Whether it sends the names of the controls with each picture.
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
            more = self._real(data, right) if self.lists else {}
            self.session.result(
                m.Result(self.session.epoch, data["id"], "done", self.shown, serious=serious, **more)
            )
        asyncio.get_running_loop().call_later(SHOW_S + self.task.slow, self.show, self.done)

    def _real(self, data: dict[str, Any], right: bool) -> dict[str, Any]:
        """The control that a step hit, and what the device read of it."""
        named, before = data.get("target"), self.focus
        hit = m.Target(named["label"], named["role"].replace("_", " ")) if named else None
        if data["kind"] == "click" and hit is not None:
            self.focus = hit
        keyboard = self.focus or m.Target(DOCUMENT.label, DOCUMENT.role)
        found = {"target": keyboard if data["kind"] in ("type", "key") else hit}
        if not self.reads:
            return found
        return {**found, "read": _read(data, right, moved=self.focus != before)}

    def _list(self, number: int, done: int) -> None:
        """The device lists the controls of a picture that is still the newest but for a clock."""
        if self.session is None or self.looks[self.shown] != done:
            return
        there = (*BAR, DOCUMENT, *_controls(self.task), *self.task.screen(done))
        self.session.controls(m.Names(self.session.epoch, number, tuple(dict.fromkeys(there))))

    def show(self, done: int = 0) -> None:
        """The screen shows the first ``done`` steps now."""
        place = parse_line(self.task.lines[done - 1]).action if done else None
        x, y = (place.x, place.y) if place is not None else (None, None)
        if self.lists and not self.shown:
            self._send(done, (0, 0, 1000, 1000))
            return
        if self.lists:
            x, y = self._where(done)
        self._send(done, (max(0, (x or 500) - 60), max(0, (y or 500) - 20), 300, 200))

    def _where(self, done: int) -> tuple[int | None, int | None]:
        """What came shows where it is and not at its button, a text and a key where the keyboard is."""
        there = self.task.screen(done - 1) if done else ()
        new = [(one.x, one.y) for one in self.task.screen(done) if one not in there]
        steps = (parse_line(line).action for line in self.task.lines[:done])
        clicked = [(a.x, a.y) for a in steps if a is not None and a.x is not None]
        return (*clicked, *new)[-1] if clicked or new else (DOCUMENT.x, DOCUMENT.y)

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
        if self.lists:
            asyncio.get_running_loop().call_later(LIST_S, self._list, self.shown, done)
        elif self.names:
            controls = targets(self.task.lines)
            if controls:
                self.session.controls(m.Names(self.session.epoch, self.shown, controls))


BAR = (Control("Apple", "menu bar item", 10, 12), Control("Pages", "menu bar item", 50, 12))
DOCUMENT = Control("Document", "text area", 500, 500)


def _controls(task: Task) -> tuple[Control, ...]:
    """Those that the steps are for. A menu item is there only while its menu is open."""
    actions = [parse_line(line).action for line in task.lines]
    return tuple(
        Control(a.target.label, a.target.role.replace("_", " "), a.x, a.y)
        for a in actions
        if a is not None and a.target is not None and a.x is not None and a.y is not None
        if a.target.role != "menu_item"
    )


def _read(data: dict[str, Any], right: bool, *, moved: bool) -> Reading:
    """What a device would read. Every right step of these tasks does what it is for."""
    role = data.get("target", {}).get("role", "")
    match data["kind"]:
        case "type":
            return Reading(text=(0, int(right)))
        case "key" if data["keys"][-1] in ("tab", "right", "left", "end"):
            return Reading(focus_moved=right and data["keys"] == ["tab"])
        case "key":
            return Reading(changed=right)
        case "click" if role == "checkbox":
            return Reading(state=("off", "on" if right else "off"))
    return Reading(focus_moved=moved)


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

    def __init__(self, task: Task, looks: dict[int, int], after: dict[str, int], modes: bool = True) -> None:
        self.name = "made up"
        self._modes = modes
        self._task, self._looks, self._after = task, looks, after
        self.asked = self.checks = 0

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        checks = conversation.messages[0].text == CHECK_PROMPT
        self.asked, self.checks = self.asked + (not checks), self.checks + checks
        await asyncio.sleep(FIRST_S)
        first = "mode do\n" if self._modes and self.asked == 1 else ""
        if checks:
            yield self._check(conversation)
        else:
            yield first + in_short(self._act(conversation), newest(conversation))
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


class _Reviews:
    """The reviewer of the thin loop. It reads from the newest picture whether everything is done."""

    def __init__(self, task: Task, looks: dict[int, int]) -> None:
        self._task, self._looks = task, looks
        self.asked = 0

    async def review(self, look: Look) -> Review:
        """See :class:`~maximus_server.thin.reviewing.Reviewer`."""
        self.asked += 1
        await asyncio.sleep(FIRST_S)
        done = self._looks[look.latest.number] if look.latest is not None else 0
        if done >= len(self._task.lines):
            return Review(Judged.FINISHED)
        return Review(Judged.GOING_ON, f"{done} of {len(self._task.lines)} steps show")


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


async def play(
    task: Task,
    *,
    clock: bool = False,
    areas: bool = True,
    says: bool = True,
    lists: bool = False,
    reads: bool = False,
    names: bool = True,
    modes: bool = True,
    thin: bool = False,
) -> Went:
    """One task, typed, on a screen that shows how far it is. ``modes``: the model gives the mode."""
    computer = _Computer(task, areas=areas, says=says, lists=lists or reads, reads=reads, names=names)
    model = _Knows(task, computer.looks, computer.after, modes)
    runtime = DirectRuntime(computer.on_event)
    reviews = _Reviews(task, computer.looks)
    session: LiveSession | ThinSession = LiveSession(
        model, runtime, checker=Checker(model), options=Options()
    )
    if thin:
        session = ThinSession(model, runtime, reviewer=reviews)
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
        model.checks + reviews.asked,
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
    parser.add_argument("--controls", action="store_true", help="the device lists the controls of a picture")
    parser.add_argument("--reads", action="store_true", help="and says what it read around each step")
    parser.add_argument("--no-names", action="store_true", help="the device sends no names of controls")
    parser.add_argument("--no-modes", action="store_true", help="the model never writes its mode line")
    parser.add_argument("--loop", choices=("old", "thin"), default="old", help="which loop plays them")
    args = parser.parse_args(argv)
    tasks = [replace(task, slow=task.slow + args.slow) for task in TASKS]
    device = {"clock": args.clock, "areas": not args.no_areas, "says": not args.older_app}
    device |= {"lists": args.controls, "reads": args.reads, "names": not args.no_names}
    device |= {"modes": not args.no_modes, "thin": args.loop == "thin"}
    print(table([run_virtual(play(task, **device)) for task in tasks]))


if __name__ == "__main__":
    main()
