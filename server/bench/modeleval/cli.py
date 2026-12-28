"""``python -m bench.modeleval``: compares models on the recorded cases. See ``README.md`` in this folder."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Coroutine, Mapping, Sequence
from pathlib import Path
from typing import Any

from maximus_server.models import ModelError
from maximus_server.settings import BadSettings, model_key
from maximus_server.testing.virtual import run_virtual

from . import config
from .cases import DEFAULT, BadCases, CaseSet, load
from .config import BadConfig, Config, ModelConfig, Purse
from .doubles import right, small
from .pair import RULES, together
from .report import Paired, text, write
from .run import ModelRun, run_model

#: Runs one model to its end. A real one needs a real clock and a loop of its own for its connections.
_run: Callable[[Coroutine[Any, Any, ModelRun]], ModelRun] = asyncio.run


def _say(line: str = "") -> None:
    print(line)


def _progress(line: str) -> None:
    print(line, file=sys.stderr)


def _dry(cases: CaseSet) -> tuple[list[ModelRun], list[Paired]]:
    """Two scripted models on a clock that jumps ahead, and both rules for the pair of them."""
    fast = run_virtual(run_model("scripted-small", small(cases), cases, price=config.DRY_SMALL))
    deep = run_virtual(run_model("scripted-deep", right(cases), cases, price=config.DRY_DEEP))
    return [fast, deep], [Paired(fast.name, deep.name, rule, together(fast, deep, rule)) for rule in RULES]


def _estimates(cases: CaseSet, hosted: Sequence[ModelConfig]) -> float:
    """Prints what each hosted model would be asked. Returns the sum of the costs that are known."""
    known = 0.0
    _say("What would be sent to hosted models:")
    for model in hosted:
        about = config.estimate(cases, model)
        cost = (
            "no price in the file, so only the limit holds"
            if about.usd is None
            else f"about ${about.usd:.2f}"
        )
        _say(
            f"- {model.name}: {about.questions} questions, about {about.input_tokens:,} tokens to read and "
            f"up to {about.output_tokens:,} to write: {cost}"
        )
        known += about.usd or 0.0
    _say("The estimate is rough. The pictures of the cases are made up, and they go to these services.")
    return known


def _may_spend(
    args: argparse.Namespace, env: Mapping[str, str], hosted: Sequence[ModelConfig], known: float
) -> str:
    """Why nothing may be sent. Empty if it may."""
    if not args.yes_spend:
        return "Nothing was sent. To ask these models, add --yes-spend --budget USD --out FOLDER."
    if args.budget is None or not 0 < args.budget <= config.MOST_USD:
        return f"--yes-spend needs --budget, the most to spend in USD: above 0 and up to {config.MOST_USD:g}."
    try:
        key = model_key(env)
    except BadSettings as bad:
        return str(bad)
    if key is None and any(config.needs_key(model) for model in hosted):
        return "A hosted model needs its key, in MAXIMUS_MODEL_KEY or MAXIMUS_MODEL_KEY_FILE."
    if known > args.budget:
        return f"The estimate of ${known:.2f} is more than the limit of ${args.budget:.2f}. Nothing was sent."
    if args.out is None:
        return "--yes-spend needs --out: that folder remembers what was spent, for the next run."
    return ""


async def _one(model: ModelConfig, built: Any, cases: CaseSet, purse: Purse | None) -> ModelRun:
    try:
        if hasattr(built, "check"):
            await built.check()
        return await run_model(
            model.name, built, cases, price=model.price, roles=model.roles, purse=purse, told=_progress
        )
    finally:
        if hasattr(built, "close"):
            await built.close()


def _real(args: argparse.Namespace, env: Mapping[str, str], cases: CaseSet, chosen: Config) -> int:
    hosted = [model for model in chosen.models if model.hosted]
    if hosted:
        known = _estimates(cases, hosted)
        if why := _may_spend(args, env, hosted, known):
            _say(why)
            return 2
        args.out.mkdir(parents=True, exist_ok=True)
    purse = Purse(args.budget) if hosted else None
    runs: dict[str, ModelRun] = {}
    for model in chosen.models:
        try:
            built = config.build(model, env, args.budget or 0.0, args.out or Path())
            runs[model.name] = _run(_one(model, built, cases, purse if model.hosted else None))
        except (BadConfig, ModelError) as bad:
            _say(f"{model.name} could not be asked: {bad}")
            return 2
    paired = [
        Paired(p.fast, p.deep, p.rule, together(runs[p.fast], runs[p.deep], p.rule)) for p in chosen.pairs
    ]
    _report(args, cases, list(runs.values()), paired, scripted=False)
    if purse is not None:
        _say(f"Counted for this run: ${purse.spent:.4f} of ${purse.limit:.2f}.")
    return 0


def _report(
    args: argparse.Namespace,
    cases: CaseSet,
    runs: Sequence[ModelRun],
    paired: Sequence[Paired],
    *,
    scripted: bool,
) -> None:
    _say(text(cases, runs, paired, scripted=scripted))
    if args.out is not None:
        write(args.out, cases, runs, paired, scripted=scripted)
        _say(f"Written: {args.out / 'report.md'} and {args.out / 'report.json'}")


def main(arguments: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    """Compares action and checking models on the same recorded cases."""
    parser = argparse.ArgumentParser(prog="python -m bench.modeleval", description=main.__doc__)
    parser.add_argument("--models", type=Path, help="a TOML file that names the models. See config.py")
    parser.add_argument(
        "--dry-run", action="store_true", help="scripted models only. Nothing is sent anywhere"
    )
    parser.add_argument("--yes-spend", action="store_true", help="without it, nothing goes to a hosted model")
    parser.add_argument("--budget", type=float, help="USD at most, for all runs with this --out")
    parser.add_argument("--out", type=Path, help="a folder for report.md and report.json")
    parser.add_argument("--cases", type=Path, default=DEFAULT, help="the folder of a case set")
    parser.add_argument(
        "--limit", type=int, help="only the first so many tasks and checks, to try it cheaply"
    )
    args = parser.parse_args(arguments)
    try:
        cases = load(args.cases).first(args.limit)
        if args.dry_run:
            runs, paired = _dry(cases)
            _report(args, cases, runs, paired, scripted=True)
            return 0
        if args.models is None:
            _say("Name the models with --models FILE, or try it with --dry-run.")
            return 2
        return _real(args, os.environ if env is None else env, cases, config.read_config(args.models))
    except (BadCases, BadConfig) as bad:
        _say(str(bad))
        return 2
