"""``python -m bench.replay read LOG`` and ``python -m bench.replay play``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .log_lines import NoTimes
from .play import OLD, SCENARIOS, Went, factory_of, play_all
from .requests import read_requests
from .scene import Scenario
from .table import side_by_side, table
from .told import told_all, told_request
from .trace import traced

TRIES = 10


def _read(args: argparse.Namespace) -> int:
    with Path(args.log).expanduser().open(encoding="utf-8", errors="replace") as lines:
        try:
            requests = read_requests(lines, args.since, args.until)
        except NoTimes:
            print(
                "The lines of this log have no time in front, so nothing can be measured. "
                "bench/realtasks/README.md says how to add it.",
                file=sys.stderr,
            )
            return 2
    for request in requests:
        print(told_request(request, args.words))
    print(told_all(requests))
    return 0


def _tasks(only: str) -> tuple[Scenario, ...]:
    return tuple(one for one in SCENARIOS if only.lower() in one.kind.lower())


def _play(args: argparse.Namespace) -> int:
    tasks = _tasks(args.only)
    if not tasks:
        print(f"No task has {args.only!r} in its name.", file=sys.stderr)
        return 2
    names = tuple(dict.fromkeys(args.session or [OLD]))
    if args.trace is not None:
        for name in names:
            print(traced(tasks[0], factory_of(name), args.trace))
        return 0
    went: dict[str, list[Went]] = {name: play_all(factory_of(name), args.tries, tasks) for name in names}
    for name, tries in went.items():
        print(f"{name}\n\n{table(tries)}\n")
    if len(went) > 1:
        print(side_by_side(went))
    return 0


def _count(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return number


def main(argv: Sequence[str] | None = None) -> int:
    """Runs one of the commands."""
    parser = argparse.ArgumentParser(prog="python -m bench.replay", description=__doc__)
    commands = parser.add_subparsers(required=True)
    read = commands.add_parser("read", help="what happened in a server log")
    read.add_argument("log")
    read.add_argument("--from", dest="since", default="", metavar="HH:MM:SS", help="or with a date in front")
    read.add_argument("--to", dest="until", default="", metavar="HH:MM:SS")
    read.add_argument(
        "--words",
        action="store_true",
        help="also what was said and every line of the model. Keep that private",
    )
    read.set_defaults(run=_read)
    play = commands.add_parser("play", help="made-up tasks with a model that errs")
    play.add_argument(
        "--session",
        action="append",
        metavar="old|MODULE:NAME",
        help="the class to play, or a function with the same arguments. Give it again to compare",
    )
    play.add_argument("--tries", type=_count, default=TRIES, help="of each task, each with other slips")
    play.add_argument("--only", default="", metavar="TEXT", help="only tasks with this in their name")
    play.add_argument("--trace", type=int, metavar="SEED", help="one try of the first of them, line by line")
    play.set_defaults(run=_play)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
