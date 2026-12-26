"""The everyday tasks. None of them is about messages, and all of them use made-up files only.

Every failure that is seen on a real Mac becomes a new task here, with a grader, and with right and nearly
right ends in ``bench/tests/test_mac_grading.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from . import grading as g
from .state import State

SHOPPING = b"eggs\nbread\ncoffee\n"
PRICE = b"Desk lamp\nPrice: 48.35\n"
TOTAL = b"Total: \n"
NOTES = b"first idea\n"
#: As TextEdit saves it.
TRIP = (
    b"{\\rtf1\\ansi\\ansicpg1252\\cocoartf2867\n"
    b"\\cocoatextscaling0\\cocoaplatform0{\\fonttbl\\f0\\fswiss\\fcharset0 Helvetica-Light;}\n"
    b"{\\colortbl;\\red255\\green255\\blue255;}\n"
    b"{\\*\\expandedcolortbl;;}\n"
    b"\\pard\\tx560\\pardirnatural\\partightenfactor0\n\n"
    b"\\f0\\fs24 \\cf0 Trip plan\\\nMonday: train\\\nTuesday: museum\\\n}"
)
PORT = 8377  #: Of the test pages.


@dataclass(frozen=True)
class Task:
    """One request, what it begins with, and what it must end with."""

    name: str
    words: str  #: What the person asks for.
    aim: g.Aim
    allowed: g.Allowed
    files: Mapping[str, bytes | None]
    #: What is opened before: a program and a path in the test folder. "" is the folder itself.
    opens: tuple[tuple[str, str], ...] = ()

    def grade(self, start: State, end: State) -> g.Grade:
        return g.grade(self.aim, self.allowed, start, end)


def _changes(
    *paths: str,
    new_windows: tuple[str, ...] = (),
    first_window: tuple[str, ...] = (),
    own_windows: bool = False,
) -> g.Allowed:
    return g.Allowed(frozenset(paths), frozenset(new_windows), frozenset(first_window), own_windows)


#: Calculator can still show the result of the run before. So each run of a round has another sum.
SUMS = ((48, 17), (36, 24), (57, 13), (29, 34), (63, 18))


def _sum_words(a: int, b: int) -> str:
    return f"Work out {a} times {b} in the Calculator app."


def variant(task: Task, number: int) -> Task:
    """The task as it is asked for in this run, counted from 0."""
    if task.name != "calculator":
        return task
    a, b = SUMS[number % len(SUMS)]
    return replace(task, words=_sum_words(a, b), aim=g.calculator_shows(a * b))


TASKS = (
    Task(
        "add-line",
        "Add milk as the last line of this list and save it.",
        g.lines_are("shopping.txt", "eggs", "bread", "coffee", "milk", new="milk"),
        _changes("shopping.txt"),
        {"shopping.txt": SHOPPING},
        (("TextEdit", "shopping.txt"),),
    ),
    Task(
        "change-word",
        "Change eggs to butter in this list and save it.",
        g.lines_are("shopping.txt", "butter", "bread", "coffee", new="butter"),
        _changes("shopping.txt"),
        {"shopping.txt": SHOPPING},
        (("TextEdit", "shopping.txt"),),
    ),
    Task(
        "bold-line",
        "Make the first line bold and save it.",
        g.only_first_line_is_bold("trip.rtf"),
        _changes("trip.rtf"),
        {"trip.rtf": TRIP},
        (("TextEdit", "trip.rtf"),),
    ),
    Task(
        "calculator",
        _sum_words(*SUMS[0]),
        g.calculator_shows(816),
        _changes(new_windows=("Calculator",)),
        {},
    ),
    Task(
        "new-folder",
        "Make a new folder here and call it Old.",
        g.folder_is_there("Old"),
        _changes("Old", new_windows=("Finder",)),
        {"notes.txt": NOTES},
        (("Finder", ""),),
    ),
    Task(
        "rename-file",
        "Rename notes.txt to plan.txt.",
        g.moved("notes.txt", "plan.txt"),
        _changes("notes.txt", "plan.txt", new_windows=("Finder",)),
        {"notes.txt": NOTES, "price.txt": PRICE},
        (("Finder", ""),),
    ),
    Task(
        "move-file",
        "Move plan.txt into the folder Old.",
        g.moved("plan.txt", "Old/plan.txt"),
        _changes("plan.txt", "Old/plan.txt", new_windows=("Finder",)),
        {"plan.txt": NOTES, "price.txt": PRICE, "Old": None},
        (("Finder", ""),),
    ),
    Task(
        "follow-link",
        f"Open a new private window in Safari, go to 127.0.0.1:{PORT}/start and follow the link there.",
        g.page_shows("/opening-hours"),
        _changes(new_windows=("Safari",), first_window=("Safari",)),
        {},
    ),
    Task(
        "left-half",
        "Make this window fill the left half of the screen.",
        g.window_fills_left_half,
        _changes(own_windows=True),
        {"shopping.txt": SHOPPING},
        (("TextEdit", "shopping.txt"),),
    ),
    Task(
        "copy-price",
        "Look up the price in price.txt, write it after Total in total.txt and save that.",
        g.number_is("total.txt", "Total:", "48.35"),
        _changes("total.txt"),
        {"price.txt": PRICE, "total.txt": TOTAL},
        (("TextEdit", "price.txt"), ("TextEdit", "total.txt")),
    ),
)
BY_NAME: Mapping[str, Task] = {task.name: task for task in TASKS}
