"""Ends a rented machine at a fixed time, whatever else happens on it.

The guard is a program of its own. It goes on when the comparison crashes, hangs or is stopped, and when the
terminal is closed. Nothing can move its end to a later time. It is one of four limits.
See ``bench/GPU_RUN.md``.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

STATE = "guard.json"
BEAT = "downloading"  #: This file is touched for as long as a download goes on.
AGAIN_S = 20.0  #: How long to wait before ending the machine is tried again.
#: Ends a container from the inside, by asking its first program to stop. No program is needed for it.
CONTAINER = "end-this-container"


class Unguarded(ValueError):
    """There is no guard, or it cannot be started."""


@dataclass(frozen=True)
class Guard:
    """A guard that was started. The file holds no price and no command."""

    pid: int
    ends: float  #: Seconds since 1970.

    @property
    def left_s(self) -> float:
        """How long the machine still has."""
        return self.ends - time.time()

    @property
    def alive(self) -> bool:
        """Whether the program still runs."""
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:  # on Linux, a program that has ended keeps its number until somebody asks how it ended
            return (
                Path(f"/proc/{self.pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0] != "Z"
            )
        except (OSError, IndexError):
            return True


def minutes_for(minutes: float, budget: float | None, price: float | None) -> float:
    """The time limit, or less if the money ends sooner."""
    if (budget is None) != (price is None):
        raise Unguarded("a budget needs a price per hour, and the other way round")
    if budget is not None and price is not None:
        if budget <= 0 or price <= 0:
            raise Unguarded("the budget and the price must be more than 0")
        minutes = min(minutes, budget / price * 60)
    if not 0 < minutes <= 24 * 60:
        raise Unguarded("the time limit must be between 0 and 24 hours")
    return minutes


def find(folder: Path) -> Guard | None:
    """The guard of this machine, if it has one that runs."""
    try:
        content = json.loads((folder / STATE).read_text(encoding="utf-8"))
        guard = Guard(int(content["pid"]), float(content["ends"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    # The file may come from another machine, where another program had this number.
    return guard if guard.alive and _is_guard(guard.pid) else None


def _is_guard(pid: int) -> bool:
    try:
        command = Path(f"/proc/{pid}/cmdline").read_text(encoding="utf-8")
    except OSError:  # not Linux
        asked = ["/bin/ps", "-ww", "-o", "command=", "-p", str(pid)]
        command = subprocess.run(asked, capture_output=True, text=True, check=False).stdout  # noqa: S603
    return Path(__file__).name in command and "watch" in command


def start(folder: Path, minutes: float, then: Sequence[str], idle: float = 0) -> Guard:
    """Starts the guard. ``then`` are the commands that end the machine, in the order to try them.

    With ``idle``, the machine also ends when no result was saved in ``folder`` for so many minutes.
    """
    if (known := find(folder)) is not None:
        raise Unguarded(f"a guard runs already and ends the machine in {known.left_s / 60:.0f} minutes")
    if not then:
        raise Unguarded("say how to end the machine")
    for command in then:
        if not shlex.split(command):
            raise Unguarded("a command is empty")
    folder.mkdir(parents=True, exist_ok=True)
    ends = time.time() + minutes * 60
    with (folder / "guard.log").open("ab") as log:
        running = subprocess.Popen(  # noqa: S603
            [
                sys.executable, str(Path(__file__).resolve()), "watch",
                str(ends), str(folder.resolve()), str(idle * 60), *then,
            ],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, cwd="/",
        )  # fmt: skip
    (folder / STATE).write_text(json.dumps({"pid": running.pid, "ends": ends}) + "\n", encoding="utf-8")
    return Guard(running.pid, ends)


def watch(ends: float, then: Sequence[str], *, again: float = AGAIN_S, idle: Idle | None = None) -> None:
    """Waits, then ends the machine, and tries for as long as it is still there."""
    while (left := ends - time.time()) > 0 and not (idle and idle.too_long()):
        time.sleep(min(2.0, left))  # in small steps, because a machine may sleep in between
    print(f"guard: {'the time is up' if left <= 0 else 'nothing happened any more'}", flush=True)
    while True:
        for command in then:
            print(f"guard: {_end(command)}", flush=True)
            time.sleep(again)


@dataclass(frozen=True)
class Idle:
    """Notices when no result is saved and nothing is downloaded any more."""

    folder: Path
    seconds: float
    since: float

    def too_long(self) -> bool:
        """Whether the newest file, or the start of the guard, is too old."""
        newest = self.since
        for path in (self.folder / BEAT, *self.folder.glob("*.jsonl")):
            with suppress(OSError):  # it may be gone by now
                newest = max(newest, path.stat().st_mtime)
        return time.time() - newest > self.seconds


def _end(command: str) -> str:
    try:
        if command == CONTAINER:
            os.kill(1, signal.SIGTERM)
            return "asked the first program to stop"
        parts = shlex.split(command)
        return f"{parts[0]} ended with {subprocess.run(parts, timeout=60, check=False).returncode}"  # noqa: S603
    except (OSError, subprocess.SubprocessError) as error:
        return f"could not end the machine: {type(error).__name__}"


def main(arguments: Sequence[str] | None = None) -> None:
    """The guard's own program. It needs nothing but Python, so it can start before anything is installed."""
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", help="start a guard, or keep the one that runs")
    begin.add_argument("folder", type=Path)
    begin.add_argument("minutes", type=float)
    begin.add_argument("--idle", type=float, default=30.0, help="minutes without a result, 0 for never")
    begin.add_argument("--then", nargs="+", default=[CONTAINER])
    own = commands.add_parser("watch", help="for the guard itself")
    own.add_argument("ends", type=float)
    own.add_argument("folder", type=Path)
    own.add_argument("idle", type=float)
    own.add_argument("then", nargs="+")
    args = parser.parse_args(arguments)
    if args.command == "start":
        found = find(args.folder) or start(
            args.folder, minutes_for(args.minutes, None, None), args.then, args.idle
        )
        print(f"This machine ends in {found.left_s / 60:.0f} minutes, or sooner if nothing happens.")
        return
    watch(args.ends, args.then, idle=Idle(args.folder, args.idle, time.time()) if args.idle else None)


if __name__ == "__main__":
    main()
