"""``python -m bench.realtasks tasks``, ``run`` and ``compare``. README.md says how to use them."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .compare import NoTimes, results, table
from .runs import load, run_all
from .tasks import TASKS

RUNS = Path("~/.local/state/maximus/realtasks.jsonl")
NO_TIMES = "The lines of the log have no time in front. README.md says how to add it: see stamp.py."


def _tasks(args: argparse.Namespace) -> int:
    for number, task in enumerate(TASKS, 1):
        print(f"{number}. {task.name}\n   Before: {task.start}\n   Type: {task.say}")
        print(f"   Finished if: {task.finished}\n   To clean up: {task.reset}\n")
    return 0


def _run(args: argparse.Namespace) -> int:
    log = Path(args.log).expanduser().resolve()
    if not log.is_file():
        print(f"There is no log at {log}. Start the server first.", file=sys.stderr)
        return 2
    tasks = [task for number, task in enumerate(TASKS, 1) if not args.only or number in args.only]
    count = run_all(tasks, args.server, str(log), args.runs.expanduser(), input, print)
    print(f"\n{count} tasks kept in {args.runs}.")
    return 0


def _compare(args: argparse.Namespace) -> int:
    try:
        runs = load(args.runs.expanduser())
        if not runs:
            print(f"There are no runs in {args.runs}.", file=sys.stderr)
            return 2
        print(table(results(runs)))
    except NoTimes:
        print(NO_TIMES, file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Runs one of the commands."""
    parser = argparse.ArgumentParser(prog="python -m bench.realtasks", description=__doc__)
    parser.add_argument("--runs", type=Path, default=RUNS, help=f"where the runs are kept: {RUNS}")
    commands = parser.add_subparsers(required=True)
    commands.add_parser("tasks", help="shows the five tasks").set_defaults(run=_tasks)
    run = commands.add_parser("run", help="goes through the tasks with you, on the server that runs now")
    run.add_argument("server", help="how the table calls it, such as old or thin")
    run.add_argument("log", help="the log of this server")
    run.add_argument("--only", type=int, nargs="+", choices=range(1, len(TASKS) + 1), metavar="NUMBER")
    run.set_defaults(run=_run)
    commands.add_parser("compare", help="the table of all runs").set_defaults(run=_compare)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
