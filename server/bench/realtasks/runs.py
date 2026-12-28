"""Asks the person through the tasks and keeps when each ran and how it ended. It keeps no words."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from .tasks import Task

STOP_AFTER = "3 minutes"
_STAMP = "%Y-%m-%d %H:%M:%S"
_ANSWERS = {"y": True, "yes": True, "n": False, "no": False}

Ask = Callable[[str], str]
Show = Callable[[str], None]


@dataclass(frozen=True)
class Run:
    """One task on one server."""

    server: str
    task: str
    began: str
    ended: str
    finished: bool
    log: str


def load(path: Path) -> tuple[Run, ...]:
    """What was kept so far. Raises :class:`ValueError` for a file that is something else."""
    if not path.exists():
        return ()
    try:
        return tuple(Run(**json.loads(line)) for line in path.read_text("utf-8").splitlines() if line.strip())
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError(f"{path} was not written by this program") from error


def keep(path: Path, run: Run) -> None:
    """Adds one to the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(asdict(run)) + "\n")


def _yes_or_no(ask: Ask, question: str) -> bool:
    while (answer := _ANSWERS.get(ask(question).strip().lower())) is None:
        pass
    return answer


def run_task(
    task: Task, server: str, log: str, ask: Ask, show: Show, now: Callable[[], datetime] = datetime.now
) -> Run | None:
    """Goes through one task with the person. ``None`` if they leave it out."""
    show(f"\n{task.name.upper()}\n  Before: {task.start}\n  Type into Maximus: {task.say}")
    if ask("Press Return right before you send it (or s and Return to skip): ").strip().lower() == "s":
        return None
    began = now()
    ask(f"Press Return when Maximus has ended, or stop it after {STOP_AFTER}: ")
    ended = now()
    show(f"  It counts as finished if: {task.finished}")
    finished = _yes_or_no(ask, "Is that so? (y/n): ")
    show(f"  To clean up: {task.reset}")
    return Run(server, task.name, began.strftime(_STAMP), ended.strftime(_STAMP), finished, log)


def run_all(tasks: Iterable[Task], server: str, log: str, path: Path, ask: Ask, show: Show) -> int:
    """Goes through all of them and keeps each at once. Returns how many ran."""
    count = 0
    for task in tasks:
        run = run_task(task, server, log, ask, show)
        if run is not None:
            keep(path, run)
            count += 1
    return count
