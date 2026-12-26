"""``python -m bench.mac``: everyday tasks on a real Mac. See ``bench/mac/README.md``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from . import folder, log, page, results, runs
from .grading import NotRead
from .tasks import BY_NAME, PORT, TASKS

HOME = Path.home()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m bench.mac", description=__doc__)
    parser.add_argument(
        "--folder", type=Path, default=HOME / "maximus-ten-tasks", help="for test files and results"
    )
    parser.add_argument("--app", type=Path, default=HOME / "maximus-try" / "Maximus Try.app")
    parser.add_argument("--checkout", type=Path, default=HOME / "maximus-try", help="of the server that runs")
    parser.add_argument("--log", type=Path, help="default: the newest one in the logs folder of the checkout")
    parser.add_argument("--spent", type=Path, default=HOME / ".local" / "state" / "maximus" / "spent.json")
    parser.add_argument(
        "--model", default="inkling-2-small", help="the model that the server was started with"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tasks", help="what is asked for in each task")
    begin = commands.add_parser("begin", help="make one run ready")
    begin.add_argument("task", choices=list(BY_NAME))
    begin.add_argument("--most", type=float, default=0.80, help="USD that all runs so far may have cost")
    end = commands.add_parser("end", help="grade the run and write its line")
    end.add_argument("--calculator", help="what Calculator shows as its result")
    end.add_argument("--private", choices=["yes", "no"], help="whether the browser window is private")
    end.add_argument(
        "--wrong-button", action="append", default=[], help="a button that was hit instead of another"
    )
    end.add_argument("--needed-card", action="append", default=[], help="a card that had to be there")
    end.add_argument("--needless-card", action="append", default=[], help="a card that nobody needed")
    end.add_argument("--stuck", default="", help="where it got stuck, in a few words")
    end.add_argument("--void", default="", help="why this run does not count")
    commands.add_parser("summary", help="all runs so far")
    commands.add_parser("pages", help="serve the test pages, until Control+C")
    return parser


def _places(args: argparse.Namespace) -> runs.Places:
    logs = sorted((args.checkout / "logs").glob("*.log"))
    return runs.Places(
        work=args.folder / "desk",
        state=args.folder / "results" / "under-way.json",
        app=args.app,
        checkout=args.checkout,
        log=args.log or (logs[-1] if logs else args.checkout / "logs" / "none.log"),
        spent=args.spent,
    )


def _tasks(args: argparse.Namespace) -> None:
    del args
    for task in TASKS:
        print(f"{task.name}: {task.words}")


def _begin(args: argparse.Namespace) -> None:
    places = _places(args)
    if args.task == "follow-link" and page.shown(PORT) is None:
        raise runs.NotReady("the test pages are not there. Start them with: python -m bench.mac pages")
    before = results.read(args.folder / "results" / "runs.jsonl")
    cost = sum(line.usd or 0.0 for line in before)
    if cost >= args.most:
        raise runs.NotReady(f"the runs so far cost {cost:.2f} USD, and {args.most:.2f} is the limit")
    folder.make(places.work)
    with places.log.open(encoding="utf-8", errors="replace") as lines:
        service = log.service(lines)
    model = f"{args.model} at {service}" if service else args.model
    number = sum(line.task == args.task for line in before)
    task = runs.begin(args.task, places, runs.Mac(pages=lambda: page.shown(PORT)), model, number)
    print(f"Ready. Ask for this: {task.words}")


def _end(args: argparse.Namespace) -> None:
    seen = runs.Seen(
        calculator=args.calculator,
        private=None if args.private is None else args.private == "yes",
        wrong_buttons=tuple(args.wrong_button),
        needed_cards=tuple(args.needed_card),
        needless_cards=tuple(args.needless_card),
        stuck=args.stuck,
        void=args.void,
    )
    line, left = runs.end(_places(args), runs.Mac(pages=lambda: page.shown(PORT)), seen)
    results.write(args.folder / "results" / "runs.jsonl", line)
    print(
        "does not count"
        if line.void
        else "passed"
        if line.passed
        else f"failed: {'; '.join((*line.aim, *line.beside))}"
    )
    for window in left:
        print(f"Close without saving: window {window.number} of {window.app}")


def _summary(args: argparse.Namespace) -> None:
    print(results.summary(results.read(args.folder / "results" / "runs.jsonl")))


def _pages(args: argparse.Namespace) -> None:
    places = _places(args)
    with places.log.open(encoding="utf-8", errors="replace") as file:
        lines = file.readlines()
    about = {
        "build": runs.checksum(places.app),
        "server": runs.commit(places.checkout, lines),
        "model": args.model,
    }
    with page.server(PORT, args.folder / "results" / "reaction.jsonl", about) as serving:
        print(f"http://{page.HOST}:{PORT}/reaction and http://{page.HOST}:{PORT}/start", flush=True)
        serving.serve_forever()


_DO: dict[str, Callable[[argparse.Namespace], None]] = {
    "tasks": _tasks, "begin": _begin, "end": _end, "summary": _summary, "pages": _pages,
}  # fmt: skip


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        _DO[args.command](args)
    except (runs.NotReady, NotRead, folder.NotOurs, OSError) as why:
        print(f"bench.mac: {why}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
