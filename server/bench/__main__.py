"""``python -m bench``: compares models on made-up screens and speech. See ``bench/README.md``."""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import sys
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from maximus_server.models.making import model_from
from maximus_server.models.places import InPixelsHeld
from maximus_server.models.profile import DEFAULT, TESTED_WITH, read_live, read_profile
from maximus_server.models.vllm import VllmModel
from maximus_server.testing.virtual import run_virtual

from . import commands as more
from . import delays, quality, report, setup
from .cases import CASES, Case
from .errands.cases import PRACTICE
from .errands.exam import EXAM as ERRAND_EXAM
from .fake import FAKES, FakeModel
from .hosted import KEY as HOSTED_KEY
from .more_cases import FULL
from .own import stoppable
from .run import CaseResult, MakeModel, run_all


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m bench", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="play the cases against one model")
    run.add_argument("--fake", choices=sorted(FAKES), help="use a fake model instead of a server")
    run.add_argument("--model", help="the model's name, as the server knows it")
    run.add_argument("--revision", help="the full commit of the model repository that is served")
    run.add_argument("--precision", help="such as BF16 or FP8")
    run.add_argument("--hardware", help="such as '1x H200 141 GB'")
    run.add_argument("--url", default="http://127.0.0.1:8000/v1", help="the server's address")
    run.add_argument(
        "--hosted", action="store_true", help=f"ask a hosted service. Its key is in {HOSTED_KEY}"
    )
    run.add_argument("--provider", help="with --hosted: who runs the model. Without it, all are listed")
    run.add_argument("--limit", type=float, help="with --hosted: spend at most this much, in dollars")
    run.add_argument("--looks", type=int, default=3, choices=(1, 2, 3), help="with --hosted: how often")
    run.add_argument(
        "--names", type=float, default=0, help="with --hosted: tell it this share of the controls"
    )
    run.add_argument("--file", type=Path, help="the model's file, which says how it has to be asked")
    run.add_argument("--second-file", type=Path, help="with --hosted: the file of a second model")
    run.add_argument("--places", choices=("thousandths", "pixels"), default="", help="how it gives places")
    run.add_argument("--second", default="", help="with --hosted: a second model for what matters")
    run.add_argument("--second-provider", help="with --second: who runs it")
    run.add_argument("--second-places", choices=("thousandths", "pixels"), default="")
    run.add_argument("--repeats", type=int, default=5)
    known = [*(c.name for c in FULL), *(e.name for e in PRACTICE)]
    run.add_argument("--case", action="append", choices=known, help="only this one")
    run.add_argument(
        "--errands", choices=("practice", "exam"), help="with --hosted: the apps that answer like real ones"
    )
    run.add_argument("--exam", action="store_true", help="with --hosted: the cases nobody may practise on")
    run.add_argument("--full", action="store_true", help="all cases, and not only the first 18")
    run.add_argument("--out", type=Path, required=True, help="a new results file")
    compare = commands.add_parser("compare", help="put results files side by side")
    compare.add_argument("files", nargs="+", type=Path)
    own = commands.add_parser("delays", help="measure what the server itself adds, without a model")
    own.add_argument("--rounds", type=int, default=50)
    more.add(commands)
    return parser


def _tell(result: CaseResult) -> None:
    first = "none" if result.first_action_ms is None else f"{result.first_action_ms:.0f} ms"
    print(f"{result.case:22} {result.why or 'ok':14} first action {first}", file=sys.stderr)


def _run_fake(args: argparse.Namespace, cases: Sequence[Case]) -> dict[str, object]:
    habits = FAKES[args.fake]

    def make(case: Case, frames: object, seed: int) -> FakeModel:
        return FakeModel(case, frames, habits, seed)  # type: ignore[arg-type]

    results = run_virtual(run_all(cases, make, args.repeats, _tell))
    return report.document({**setup.fake(args.fake, args.repeats, cases), "complete": True}, results)


async def _play_real(
    model: VllmModel | InPixelsHeld, cases: Sequence[Case], repeats: int, tell: Callable[[CaseResult], None]
) -> None:
    make: MakeModel = lambda *_: model  # noqa: E731
    try:
        # Not measured: the first requests also load code paths and fill the cache with the prompt.
        await run_all(cases[:2], make, 1, run=secrets.token_hex(8))
        await run_all(cases, make, repeats, tell, run=secrets.token_hex(8))
    finally:
        await model.close()


def _until_stopped(play: Coroutine[Any, Any, None]) -> bool:
    """Runs to the end, or until Ctrl+C or a closed terminal. Whether it got to the end."""
    with stoppable():
        try:
            asyncio.run(play)
        except KeyboardInterrupt:
            print("bench: stopped early. What was measured so far is kept", file=sys.stderr)
            return False
    return True


def _run_real(args: argparse.Namespace, cases: Sequence[Case]) -> dict[str, object]:
    key = os.environ.get(more.KEY)
    facts = {k: getattr(args, k) or "" for k in ("model", "revision", "precision", "hardware")}
    setup.real({**facts, "server": "not asked yet"}, args.repeats, DEFAULT, cases)  # before anything is sent
    server = setup.ask_server(args.url, args.model, key)
    profile = read_profile(args.file) if args.file else DEFAULT
    described = setup.real({**facts, "server": server}, args.repeats, profile, cases)
    model = model_from(profile, args.model, args.url, api_key=key)
    results: list[CaseResult] = []

    def keep(result: CaseResult) -> None:
        results.append(result)
        _tell(result)

    complete = _until_stopped(_play_real(model, cases, args.repeats, keep))
    return report.document({**described, "complete": complete}, results)


def _with_files(args: argparse.Namespace) -> argparse.Namespace:
    """What the files of the models say, where the command does not say it."""
    told = dict(vars(args))
    for file, names in (
        (args.file, ("model", "provider", "places")),
        (args.second_file, ("second", "second_provider", "second_places")),
    ):
        if file is not None:
            tested = read_live(file).get(TESTED_WITH, {})
            said = (tested.get("model"), tested.get("provider"), read_profile(file).places)
            told |= {name: told[name] or value for name, value in zip(names, said, strict=True)}
    return argparse.Namespace(**told)


def _plan(args: argparse.Namespace) -> quality.Plan:
    if args.errands:
        chosen = PRACTICE if args.errands == "practice" else ERRAND_EXAM
        return quality.errands(chosen, args.case or ())
    return quality.exam() if args.exam else quality.only(args.case or ())


def _run_hosted(args: argparse.Namespace) -> int:
    args = _with_files(args)
    if not args.model or args.limit is None:
        raise setup.Unfit("a hosted run needs --model and --limit")
    if args.out.suffix != ".jsonl":
        raise setup.Unfit("the results of a hosted run are a .jsonl file")
    key = os.environ.get(HOSTED_KEY, "")
    if not 0 <= args.names <= 1:
        raise setup.Unfit("--names is a share from 0 to 1")
    help_ = {name: getattr(args, name) for name in ("names", "places", "second", "second_places")}
    if (args.exam or args.errands) and not args.places:
        raise setup.Unfit("this needs to know how the model gives places. Use --file or --places")
    plan = replace(_plan(args), **help_)
    return quality.run(
        key, args.model, args.provider, args.limit, args.out, plan, args.looks, args.second_provider
    )


def _delays(rounds: int) -> str:
    if rounds < 1:
        raise setup.Unfit("rounds must be at least 1")
    where = setup.common(rounds)
    versions = ", ".join(f"{name} {found}" for name, found in where["versions"].items())
    return f"{delays.table(delays.measure(rounds))}\n{rounds} rounds on {where['client']}, {versions}\n"


def main(arguments: Sequence[str] | None = None) -> int:
    """Runs a command and returns the exit code."""
    args = _parser().parse_args(arguments)
    try:
        if args.command in more.RUN:
            return more.run(args)
        if args.command == "compare":
            print(report.compare([report.read(path) for path in args.files]), end="")
            return 0
        if args.command == "delays":
            print(_delays(args.rounds), end="")
            return 0
        if args.hosted:
            return _run_hosted(args)
        if args.repeats < 1:
            raise setup.Unfit("repeats must be at least 1")
        if args.out.exists():
            raise setup.Unfit(f"{args.out} exists already")
        known = FULL if args.full or args.case else CASES
        cases = [c for c in known if not args.case or c.name in args.case]
        content = _run_fake(args, cases) if args.fake else _run_real(args, cases)
        report.write(args.out, content)
        print(report.compare([content]), end="")
    except (ValueError, OSError) as bad:
        print(f"bench: {bad}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
