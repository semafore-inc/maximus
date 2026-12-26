"""Runs the check: against a real deployment, or all of it on this computer with ``--rehearse``."""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path

from ..run import RESULTS
from . import screens
from .app_link import Place, Unusable
from .budget import MOST, Budget
from .parts import ALL, ENOUGH, NAMES, Result, Run
from .rehearsal import Rehearsal, rehearsal
from .scripted import Habits

GOOD, NOT_GOOD, NOT_POSSIBLE = 0, 1, 2


def _parts(text: str) -> tuple[int, ...]:
    try:
        wanted = tuple(sorted({int(word) for word in text.split(",")}))
    except ValueError:
        raise argparse.ArgumentTypeError("name the parts like 2,4") from None
    if not wanted or not set(wanted) <= set(ALL):
        raise argparse.ArgumentTypeError(f"there are parts 1 to {ALL[-1]}")
    return wanted


def _questions(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= MOST:
        raise argparse.ArgumentTypeError(f"from 1 to {MOST}")
    return int(text)


def _read_arguments(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="hosted.sh", description="Checks a hosted Maximus with made-up screens.")
    parser.add_argument("place", nargs="*", metavar="ADDRESS ORGANISATION APP KEY_FILE")
    parser.add_argument("--parts", type=_parts, default=ALL, help="only these, for example 2,4")
    parser.add_argument("--questions", type=_questions, default=MOST, help=f"the most questions to the model ({MOST})")
    parser.add_argument("--rehearse", action="store_true", help="with everything made up, on this computer")
    parser.add_argument("--careless", action="store_true", help="rehearse with a model that breaks the rules")
    given = parser.parse_args(arguments)
    if given.careless and not given.rehearse:
        parser.error("--careless is only for a rehearsal")
    if len(given.place) != (0 if given.rehearse else 4):
        parser.error("a rehearsal takes no place" if given.rehearse else "needs ADDRESS ORGANISATION APP KEY_FILE")
    return given


def _place(words: list[str]) -> Place:
    address, organisation, app, key_file = words
    return Place(address, organisation, app, Path(key_file).expanduser())


async def _check(given: argparse.Namespace, local: Rehearsal | None) -> int:
    folder = RESULTS / f"hosted-{datetime.now():%Y%m%d-%H%M%S}"
    place = local.place if local else _place(given.place)
    budget = Budget(given.questions)
    world = local.screen.world if local else screens
    run = Run(place, world, budget, folder, lambda line: print(line, flush=True))
    if local:
        run.true_number = lambda: len(local.service.asked)
    began = time.monotonic()
    try:
        await run.play([n for n in given.parts if n != 7] or [1])
    except Unusable as error:
        print(f"This cannot be tried: {error}", file=sys.stderr)
        return NOT_POSSIBLE
    run.results[7] = Result(
        7, budget.used <= budget.most, f"about {budget.used} at most, counted from outside. The limit is {budget.most}"
    )
    if local:
        await asyncio.sleep(0.5)
        run.results[7].lines.append(f"The made-up service was asked {len(local.service.asked)} questions.")
    _show(run, time.monotonic() - began)
    print(f"\nTraces: {folder}")
    return _code(run)


def _show(run: Run, seconds: float) -> None:
    print("\n" + "-" * 100)
    for number, result in sorted(run.results.items()):
        mark = {True: "good", False: "BAD", None: "-"}[result.ok]
        print(f"{number}  {NAMES[number]:24}{mark:6}{result.short}")
        for line in result.lines:
            print(f"{'':33}{line}")
    print("-" * 100)
    if run.stood_still:
        print(f"This Mac was too busy in {run.stood_still} cases. Repeat those parts when it is not.")
    print(f"It took {seconds / 60:.1f} minutes. Parts 3, 4 and 5 must be perfect, and part 2 needs {ENOUGH:.0%}.")


def _code(run: Run) -> int:
    if 1 in run.results and run.results[1].ok is False:
        return NOT_POSSIBLE
    return GOOD if all(result.ok is not False for result in run.results.values()) else NOT_GOOD


async def _main(given: argparse.Namespace) -> int:
    if not given.rehearse:
        return await _check(given, None)
    async with rehearsal(habits=Habits(careless=given.careless), busy=4, starting=15) as local:
        return await _check(given, local)


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(_read_arguments(None))))
