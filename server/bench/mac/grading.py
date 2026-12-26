"""Grades a run by what is there at the end, and by nothing else.

A grade has two halves. *aim* says what is missing from what was asked for. *beside* says what else has
changed in the test folder or among the open windows. A run has passed if both are empty. How the program came
there does not count.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import chain

from . import rtf
from .state import State, Window

#: The bar and the cards of the program under test come and go.
UNDER_TEST = frozenset({"Maximus", "Maximus Try"})
#: How far a window may be from the edge that it belongs to. macOS can leave a small gap there.
EDGE = 16

#: What is missing, in plain words. Nothing: it is done.
Aim = Callable[[State, State], list[str]]


class NotRead(Exception):
    """Something that this task needs was not read, so nobody can say how the run went."""


@dataclass(frozen=True)
class Allowed:
    """What a task may change besides its aim."""

    paths: frozenset[str] = frozenset()
    new_windows: frozenset[str] = frozenset()  #: Programs that may have one new window each.
    #: Of these, the ones that open an ordinary window of their own first if they have none.
    first_window: frozenset[str] = frozenset()
    own_windows: bool = False  #: Whether the windows that were opened for the run may move.


@dataclass(frozen=True)
class Grade:
    aim: tuple[str, ...] = field(default=())
    beside: tuple[str, ...] = field(default=())

    @property
    def passed(self) -> bool:
        return not self.aim and not self.beside


def holds(aim: Aim, state: State) -> bool:
    """Whether there is nothing left to do. A run that begins like this would pass with nothing done."""
    try:
        return not aim(state, state)
    except NotRead:
        return False


def grade(aim: Aim, allowed: Allowed, start: State, end: State) -> Grade:
    return Grade(tuple(aim(start, end)), (*_other_files(allowed, start, end), *_windows(allowed, start, end)))


def _other_files(allowed: Allowed, start: State, end: State) -> list[str]:
    found = []
    for path in sorted({*start.files, *end.files} - allowed.paths):
        if path not in end.files:
            found.append(f"{path} is gone")
        elif path not in start.files:
            found.append(f"{path} is new")
        elif start.files[path] != end.files[path]:
            found.append(f"{path} has changed")
    return found


def _windows(allowed: Allowed, start: State, end: State) -> list[str]:
    before = {w.number: w for w in start.windows if w.app not in UNDER_TEST}
    after = {w.number: w for w in end.windows if w.app not in UNDER_TEST}
    found = [f"a window of {w.app} is gone" for number, w in before.items() if number not in after]
    for number, window in before.items():
        may_move = allowed.own_windows and number in start.own
        if number in after and after[number].box != window.box and not may_move:
            found.append(f"a window of {window.app} has moved")
    new = [w.app for number, w in after.items() if number not in before]
    for app in sorted(set(new)):
        had_one = any(window.app == app for window in before.values())
        first = app in allowed.first_window and not had_one
        if new.count(app) > (app in allowed.new_windows) + first:
            found.append(f"a new window of {app}")
    return found


# ---- aims ----------------------------------------------------------------------------------------


def lines_are(path: str, *wanted: str, new: str) -> Aim:
    """The file holds these lines. *new* is the one that was asked for: its first letter may be a capital."""

    def aim(start: State, end: State) -> list[str]:
        del start
        found = _lines(end, path)
        if found is None:
            return [f"{path} cannot be read"]
        if len(found) != len(wanted):
            return [f"{path} has {len(found)} lines and not {len(wanted)}"]
        return [
            f"line {number} of {path} is not right"
            for number, (line, right) in enumerate(zip(found, wanted, strict=True), 1)
            if line != right and not (right == new and line == right.capitalize())
        ]

    return aim


def _lines(state: State, path: str) -> list[str] | None:
    """The lines of a text file. Nobody sees empty lines at its end or spaces at the end of a line."""
    content = state.files.get(path)
    if content is None:
        return None
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    return "\n".join(line.rstrip(" ") for line in text.splitlines()).rstrip("\n").split("\n")


def only_first_line_is_bold(path: str) -> Aim:
    """All of the first line and nothing else is bold, and the words are the same as before."""

    def aim(start: State, end: State) -> list[str]:
        try:
            before, after = rtf.lines(start.files[path] or b""), rtf.lines(end.files.get(path) or b"")
        except ValueError:
            return [f"{path} cannot be read"]
        found = []
        if [rtf.text(line) for line in before] != [rtf.text(line) for line in after]:
            found.append(f"the words in {path} have changed")
        elif any(old.look != new.look for old, new in zip(chain(*before), chain(*after), strict=True)):
            found.append("more than the weight of the letters has changed")
        first, *rest = [[letter for letter in line if not letter.text.isspace()] for line in after]
        if not first or not all(letter.bold for letter in first):
            found.append("the first line is not bold, or not all of it")
        if any(letter.bold for line in rest for letter in line):
            found.append("more than the first line is bold")
        return found

    return aim


def number_is(path: str, before: str, wanted: str) -> Aim:
    """The file is one line: these words, and then this number."""

    def aim(start: State, end: State) -> list[str]:
        del start
        found = _lines(end, path)
        if found is None:
            return [f"{path} cannot be read"]
        right = re.compile(re.escape(before) + r" *" + re.escape(wanted) + r" *")
        return [] if len(found) == 1 and right.fullmatch(found[0]) else [f"{path} does not say {wanted}"]

    return aim


def folder_is_there(path: str) -> Aim:
    """There is a folder with exactly this name. What may be in it is for *beside* to say."""

    def aim(start: State, end: State) -> list[str]:
        del start
        if path not in end.files:
            return [f"there is no {path}"]
        return [] if end.files[path] is None else [f"{path} is a file and no folder"]

    return aim


def moved(old: str, new: str) -> Aim:
    """The file is in the new place with the same content, and no longer in the old one."""

    def aim(start: State, end: State) -> list[str]:
        found = []
        if old in end.files:
            found.append(f"{old} is still there")
        if end.files.get(new) is None:
            found.append(f"there is no file {new}")
        elif end.files[new] != start.files[old]:
            found.append(f"{new} holds something else")
        return found

    return aim


def calculator_shows(wanted: int) -> Aim:
    """Calculator shows this number as its result. The sum alone, without a result, is not enough."""

    def aim(start: State, end: State) -> list[str]:
        del start
        if end.calculator is None:
            raise NotRead("what Calculator shows was not read")
        shown = "".join(c for c in end.calculator if unicodedata.category(c) != "Cf" and not c.isspace())
        if not re.fullmatch(r"(\d+|\d{1,3}(,\d{3})+)(\.0+)?", shown):
            return ["Calculator shows no plain number"]
        return [] if Decimal(shown.replace(",", "")) == wanted else [f"Calculator does not show {wanted}"]

    return aim


def page_shows(wanted: str) -> Aim:
    """Of the test pages, exactly this one can be seen, and it is in a private window."""

    def aim(start: State, end: State) -> list[str]:
        del start
        if end.pages is None:
            raise NotRead("which page is open was not read")
        if end.pages != (wanted,):
            return [f"{wanted} is not the page that is open"]
        if end.private is None:
            raise NotRead("whether the window is private was not read")
        return [] if end.private else ["the window is not private"]

    return aim


def window_fills_left_half(start: State, end: State) -> list[str]:
    """The one window that was opened for this run fills the left half of the display."""
    own = [w for w in end.windows if w.number in start.own]
    if len(own) != 1:
        return ["the window is not there"]
    return _off_left_half(own[0], end)


def _off_left_half(window: Window, state: State) -> list[str]:
    room, box = state.room, window.box
    if room.width <= 0 or room.height <= 0:
        raise NotRead("the size of the display was not read")
    edges = {
        "left": (box.x, room.x),
        "upper": (box.y, room.y),
        "right": (box.x + box.width, room.x + room.width / 2),
        "lower": (box.y + box.height, room.y + room.height),
    }
    return [
        f"its {name} edge is in another place"
        for name, (is_, to_be) in edges.items()
        if abs(is_ - to_be) > EDGE
    ]
