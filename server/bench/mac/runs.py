"""Makes one run ready, and grades it when it is over. In between, somebody says the request and watches.

This never clicks, types or closes anything. It opens the files of the task and reads.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import folder, log, windows
from .grading import NotRead, holds
from .results import Line
from .state import Box, State, Window, from_json, to_json
from .tasks import BY_NAME, Task, variant

SETTLE_S = 0.5  #: Two looks this far apart have to be the same.
LIMIT_S = 10.0
LETTERS = 12  #: Of a checksum.

Look = Callable[[], tuple[tuple[Window, ...], Box]]


class NotReady(Exception):
    """The run cannot begin or be graded as things are."""


@dataclass(frozen=True)
class Places:
    """Where everything is. Of these, only *work* and *state* are written to."""

    work: Path  #: The test folder.
    state: Path  #: The run that is under way.
    app: Path
    checkout: Path  #: Of the server that runs.
    log: Path
    spent: Path


@dataclass(frozen=True)
class Mac:
    """What is asked of the computer. Tests put their own in its place."""

    look: Look = windows.look
    show: Callable[[str, str], None] = windows.show
    pages: Callable[[], tuple[str, ...] | None] = lambda: None
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.time


def begin(name: str, places: Places, mac: Mac, model: str, number: int = 0) -> Task:
    """Puts everything in its first state and remembers it. *number* is how often this task ran before."""
    task = variant(BY_NAME[name], number)
    if places.state.exists():
        raise NotReady("the run before this one was not ended")
    server = commit(places.checkout, _log_lines(places.log))
    build = checksum(places.app)
    before, _ = mac.look()
    left = _left(places).intersection(w.number for w in before)
    if left:
        raise NotReady(f"{len(left)} windows of the run before are still open. Close them without saving")
    folder.reset(places.work, task.files)
    for app, path in task.opens:
        mac.show(app, str(places.work / path) if path else str(places.work))
    start = _start(task, places, mac, frozenset(w.number for w in before))
    if holds(task.aim, replace(start, private=True)):
        raise NotReady("what this task asks for is already there, so it would pass with nothing done")
    remembered = {
        "task": name,
        "number": number,
        "log_file": str(places.log),
        "start": to_json(start),
        "build": build,
        "server": server,
        "model": model,
        "log": places.log.stat().st_size if places.log.exists() else 0,
        "spent": spent(places.spent),
        "at": mac.now(),
    }
    places.state.parent.mkdir(parents=True, exist_ok=True)
    places.state.write_text(json.dumps(remembered))
    return task


def _left(places: Places) -> set[int]:
    """The windows that the run before this one had open at its end."""
    path = _left_file(places)
    return set(json.loads(path.read_text())) if path.exists() else set()


def _left_file(places: Places) -> Path:
    return places.state.with_name("left-open.json")


def _start(task: Task, places: Places, mac: Mac, before: frozenset[int]) -> State:
    """The first look, once the windows of the run are open."""
    apps = [app for app, _ in task.opens]
    for _ in range(round(LIMIT_S / SETTLE_S)):
        state = settled(places.work, mac)
        own = [w for w in state.windows if w.number not in before and w.app in apps]
        if len(own) == len(apps):
            return replace(state, own=frozenset(w.number for w in own))
        mac.sleep(SETTLE_S)
    raise NotReady("the windows of this task did not open. If one was open before, close it and begin again")


def settled(work: Path, mac: Mac) -> State:
    """A look that stays the same for a moment, so that no file is half written and no window half way."""
    last = _look(work, mac)
    for _ in range(round(LIMIT_S / SETTLE_S)):
        mac.sleep(SETTLE_S)
        now = _look(work, mac)
        if now == last:
            return now
        last = now
    raise NotReady("the test folder or the windows do not come to rest")


def _look(work: Path, mac: Mac) -> State:
    found, room = mac.look()
    return State(folder.read(work), found, room, pages=mac.pages())


@dataclass(frozen=True)
class Seen:
    """What only somebody who watches the run can tell."""

    calculator: str | None = None
    private: bool | None = None
    wrong_buttons: tuple[str, ...] = ()
    needed_cards: tuple[str, ...] = ()
    needless_cards: tuple[str, ...] = ()
    stuck: str = ""
    void: str = ""


def end(places: Places, mac: Mac, seen: Seen) -> tuple[Line, tuple[Window, ...]]:
    """Grades the run. Also gives the windows that it left open, for whoever closes them."""
    if not places.state.exists():
        raise NotReady("no run has begun")
    run: dict[str, Any] = json.loads(places.state.read_text())
    task, start = variant(BY_NAME[run["task"]], run["number"]), from_json(run["start"])
    now = replace(settled(places.work, mac), own=start.own, calculator=seen.calculator, private=seen.private)
    build = checksum(places.app)
    lines = _log_lines(places.log, run["log"])
    void = seen.void or _changed(run, places, build, lines)
    how = log.measured(lines)
    if how.ended == "open" and not void and not seen.stuck:
        raise NotReady("the request is still under way. Wait for its end, or say where it is stuck")
    grade = None if void else task.grade(start, now)
    before, after = run["spent"], spent(places.spent)
    line = Line(
        task=task.name,
        build=run["build"],
        server=run["server"],
        model=run["model"],
        at=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(run["at"])),
        passed=grade is not None and grade.passed,
        aim=grade.aim if grade else (),
        beside=grade.beside if grade else (),
        first_step_s=how.first_step_s,
        whole_s=how.whole_s,
        ended=how.ended,
        steps=how.steps,
        clicks_missed=how.clicks_missed,
        clicks_refused=how.clicks_refused,
        wrong_buttons=seen.wrong_buttons,
        needed_cards=seen.needed_cards,
        needless_cards=seen.needless_cards,
        person_asked=how.person_asked,
        model_questions=how.model_questions,
        usd=None if before is None or after is None or after < before else round(after - before, 6),
        stuck=seen.stuck,
        void=void,
    )
    ours = {app for app, _ in task.opens} | task.allowed.new_windows
    known = {w.number for w in start.windows} - start.own
    left = tuple(w for w in now.windows if w.number not in known and w.app in ours)
    _left_file(places).write_text(json.dumps([w.number for w in left]))
    places.state.unlink()
    return line, left


def _changed(run: Mapping[str, Any], places: Places, build: str, lines: Iterable[str]) -> str:
    """Why the run does not count: something that belongs to it is not the same any more."""
    if build != run["build"]:
        return "the app was changed during the run"
    size = places.log.stat().st_size if places.log.exists() else 0
    if str(places.log) != run["log_file"] or size < run["log"] or log.server_started(lines) is not None:
        return "the server was started again during the run"
    return ""


def checksum(app: Path) -> str:
    """Which build of the app this is."""
    program = app / "Contents" / "MacOS" / "Maximus"
    if not program.is_file():
        raise NotReady(f"there is no app at {app}")
    return hashlib.sha256(program.read_bytes()).hexdigest()[:LETTERS]


def commit(checkout: Path, lines: Iterable[str]) -> str:
    """The server's commit, and whether that is really what runs."""
    name = _git(checkout, "rev-parse", "--short=12", "HEAD")
    changed = (
        "+" if _git(checkout, "status", "--porcelain", "--untracked-files=no", "--", "server/src") else ""
    )
    started = log.server_started(lines)
    newest = max((path.stat().st_mtime for path in (checkout / "server" / "src").rglob("*.py")), default=0.0)
    return name + changed + ("" if started is not None and newest <= started else "?")


def _git(checkout: Path, *what: str) -> str:
    done = subprocess.run(["git", "-C", str(checkout), *what], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout.strip()


def spent(path: Path) -> float | None:
    """What the server has spent in all. ``None`` if it does not say."""
    try:
        found = json.loads(path.read_text())["all"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return float(found) if isinstance(found, int | float) else None


def _log_lines(path: Path, since: int = 0) -> list[str]:
    if not path.exists():
        return []
    with path.open("rb") as file:
        file.seek(since)
        return file.read().decode("utf-8", "replace").splitlines()


__all__ = ["Mac", "NotRead", "NotReady", "Places", "Seen", "begin", "end"]
