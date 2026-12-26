"""The commands for a run on a rented machine, and for its rehearsal."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import traceback
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from . import batch, decide, gate, guard, own, rehearse, scores, servers, setup
from .errands.table import table as errands_table
from .speech import soundness, voices

DEFAULT_IDLE = 30.0
BEAT_S = 20.0
KEY = "MAXIMUS_MODEL_KEY"


def add(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Adds the commands to the program."""
    ends = commands.add_parser("guard", help="end this machine at a fixed time, whatever happens")
    ends.add_argument("--out", type=Path, required=True, help="the folder for the results")
    ends.add_argument("--minutes", type=float, required=True)
    ends.add_argument("--budget", type=float, help="end sooner if this much is spent. It is not saved")
    ends.add_argument("--price", type=float, help="what the machine costs an hour. It is not saved")
    ends.add_argument(
        "--idle", type=float, default=DEFAULT_IDLE, help="end when nothing is saved for so many minutes"
    )
    ends.add_argument(
        "--then", action="append", required=True,
        help=f"the command that ends the machine, or '{guard.CONTAINER}'. Repeat it for a second way",
    )  # fmt: skip

    get = commands.add_parser("fetch", help="download the models before anything is timed")
    _which(get)

    speak = commands.add_parser("voices", help="make the sound files for the speech models, or check them")
    speak.add_argument(
        "--engine",
        choices=("kokoro", "espeak", "tones"),
        help="what makes them. Without it, they are only checked",
    )
    speak.add_argument("--voices", type=Path, required=True, help="the folder for them")

    one = commands.add_parser("model", help="measure one model, or go on where it stopped")
    _which(one)
    one.add_argument("--voices", type=Path, help="the folder that 'voices' made. Speech models need it")
    one.add_argument("--quick", action="store_true", help="only a little of everything")
    one.add_argument(
        "--spare",
        type=float,
        default=batch.Plan().spare_minutes,
        help="stop so many minutes before the guard",
    )
    one.add_argument("--feed", action="store_true", help="only the speed with a live screen")
    one.add_argument(
        "--quality", type=Path, help="the folder with the results of 'run --hosted'. A vision model needs it"
    )
    one.add_argument("--unproven", action="store_true", help="measure a vision model without them")
    one.add_argument("--no-guard", action="store_true", help="for a machine of your own that costs nothing")

    allowed = commands.add_parser("gate", help="say which models may have a GPU, by their hosted results")
    allowed.add_argument("results", nargs="+", type=Path, help="folders or files")

    allowed.add_argument("--model", action="append", help="fail unless this one may. Ask before renting")

    judge = commands.add_parser("decide", help="show the results and what follows from them")
    judge.add_argument("results", nargs="+", type=Path, help="folders or files")

    done = commands.add_parser("errands", help="show how the errands of a hosted run went")
    done.add_argument("result", type=Path)
    done.add_argument("--against", type=Path, help="an earlier run of the same errands")

    shares = commands.add_parser("scores", help="show how sure the results of hosted runs are")
    shares.add_argument("results", nargs="+", type=Path, help="folders or files")
    shares.add_argument("--against", type=Path, help="an earlier run of the same cases, for a comparison")

    _add_own(commands)

    try_out = commands.add_parser("rehearse", help="try the whole run here, with made-up models")
    try_out.add_argument("--keep", type=Path, help="keep the results in this new folder")


def _add_own(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    ours = commands.add_parser("own", help="play the exam and the old cases against a server of our own")
    ours.add_argument(
        "--url", required=True, help="its OpenAI-style address, such as http://127.0.0.1:8000/v1"
    )
    ours.add_argument("--served", required=True, help="the model's name, as the server knows it")
    ours.add_argument("--file", type=Path, required=True, help="the model's file in deploy/models")
    ours.add_argument("--revision", required=True, help="the full commit of the weights that are served")
    ours.add_argument("--precision", required=True, help="such as BF16 or FP8")
    ours.add_argument("--hardware", required=True, help="such as '1x H100 80 GB'")
    ours.add_argument("--out", type=Path, required=True, help="the folder for the results")
    ours.add_argument("--request", type=json.loads, default={}, help="JSON: more fields of every question")
    ours.add_argument("--no-thinking", action="store_true", help="turn off what thinking its file leaves on")
    ours.add_argument("--held", action="store_true", help="hold it to the line format")
    ours.add_argument("--at-once", type=int, default=1, help="so many cases at the same time")
    ours.add_argument("--minutes", type=float, default=math.inf, help="begin no question after this")


def _which(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("names", nargs="+", help="names from candidates.toml, or 'all'")
    parser.add_argument("--out", type=Path, required=True, help="the folder for the results")
    parser.add_argument("--candidates", type=Path, default=servers.CANDIDATES)


def _chosen(args: argparse.Namespace) -> list[servers.Candidate]:
    known = servers.load(args.candidates)
    if args.names == ["all"]:
        return list(known.values())
    if unknown := [name for name in args.names if name not in known]:
        raise setup.Unfit(f"unknown: {', '.join(unknown)}. Known: {', '.join(known)}")
    return [known[name] for name in args.names]


@contextmanager
def _beating(folder: Path) -> Iterator[None]:
    """Shows the guard that a download goes on. A download that hangs ends by its own limit."""
    folder.mkdir(parents=True, exist_ok=True)
    over = threading.Event()

    def beat() -> None:
        (folder / guard.BEAT).touch()
        while not over.wait(BEAT_S):
            (folder / guard.BEAT).touch()

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join()


def _guard(args: argparse.Namespace) -> int:
    minutes = guard.minutes_for(args.minutes, args.budget, args.price)
    found = guard.start(args.out, minutes, args.then, args.idle)
    print(
        f"This machine ends in {found.left_s / 60:.0f} minutes, or after {args.idle:g} without a new result."
    )
    return 0


def _fetch(args: argparse.Namespace) -> int:
    failed = 0
    args.out.mkdir(parents=True, exist_ok=True)
    for one in _chosen(args):
        try:
            with _beating(args.out):
                servers.fetch(one, args.out / "weights")
            text = f"{one.name}: ready"
        except servers.ServerError as bad:
            failed, text = 1, f"{one.name}: {bad}"
        print(text, flush=True)
        with (args.out / "fetch.log").open(
            "a", encoding="utf-8"
        ) as log:  # the guard sees that something happens
            log.write(text + "\n")
    return failed


def _unsound(folder: Path) -> list[str]:
    """What is wrong with the sound files. The tones of the rehearsal are not speech."""
    clips = voices.load(folder)
    return [] if voices.describe(folder)["voices"] == "tones" else soundness.problems(clips, folder)


def _voices(args: argparse.Namespace) -> int:
    clips = voices.make(args.voices, args.engine) if args.engine else voices.load(args.voices)
    print(f"{len(clips)} clips, {sum(c.ms for c in clips) / 60000:.1f} minutes")
    wrong = _unsound(args.voices)
    print("\n".join(wrong) or "No file is broken. Whether the words are right was not checked.")
    return int(bool(wrong))


def _proven(args: argparse.Namespace, chosen: Sequence[servers.Candidate]) -> None:
    """Refuses a vision model that has not passed the gate, before anything is downloaded."""
    if args.unproven:
        return
    files = _files([args.quality]) if args.quality else []
    if no := gate.forbidden([one.hosted or one.model for one in chosen if one.kind == "vision"], files):
        raise setup.Unfit(f"{no[0]}. See --quality")
    for one in chosen:
        found = gate.precisions(one.hosted or one.model, files) if one.kind == "vision" else set()
        if found - {one.precision.lower()}:
            print(
                f"{one.name} runs in {one.precision}. Its quality was measured in {', '.join(sorted(found))}"
            )


def _files(paths: Sequence[Path]) -> list[Path]:
    found = [f for path in paths for f in (sorted(path.glob("*.jsonl")) if path.is_dir() else [path])]
    if not found:
        raise setup.Unfit("there are no results")
    return found


def _gate(args: argparse.Namespace) -> int:
    files = _files(args.results)
    print(gate.report(files))
    no = gate.forbidden(args.model or (), files)
    print("\n".join(no), file=sys.stderr)
    return int(bool(no))


def _model(args: argparse.Namespace) -> int:
    watched = guard.find(args.out)
    if watched is None and not args.no_guard:
        raise setup.Unfit(
            "nothing ends this machine by itself. Start 'python -m bench guard' with the same --out first"
        )
    chosen = _chosen(args)
    _proven(args, chosen)
    plan = batch.feed_only() if args.feed else batch.quick() if args.quick else batch.Plan()
    plan = replace(plan, spare_minutes=args.spare)
    if any(one.kind == "speech" for one in chosen):  # said now, and not after hours
        if args.voices is None:
            raise setup.Unfit("a speech model needs --voices")
        if wrong := _unsound(args.voices):
            raise setup.Unfit(f"the voices are not as they should be: {wrong[0]}")
    failed = 0
    for one in chosen:
        try:
            with _beating(args.out):
                weights = servers.fetch(one, args.out / "weights")
            end = batch.measure(one, weights, args.out, plan, voices=args.voices, guard=watched)
        except servers.ServerError as bad:
            end = f"server error: {bad}"
        except Exception as bad:  # one model must not cost the others their turn
            traceback.print_exc()
            end = f"error: {type(bad).__name__}: {bad}"
        print(f"{one.name}: {end}", flush=True)
        failed |= end != "done"
    return int(failed)


def _decide(args: argparse.Namespace) -> int:
    files = _files(args.results)
    order = {name: n for n, name in enumerate(servers.load())}
    files.sort(key=lambda path: order.get(path.stem, len(order)))
    measured = {path.stem for path in files}
    missing = [name for name in order if name not in measured] if measured & set(order) else []
    print(decide.report(files, missing))
    return 0


def _errands(args: argparse.Namespace) -> int:
    print(errands_table(args.result, args.against))
    return 0


def _scores(args: argparse.Namespace) -> int:
    files = _files(args.results)
    print(scores.table(files), end="")
    if args.against:
        print("\n".join(scores.compared(file, args.against) for file in files))
    return 0


def _own(args: argparse.Namespace) -> int:
    if not isinstance(args.request, dict):
        raise setup.Unfit("--request must be a JSON object")
    facts = {name: getattr(args, name) for name in ("revision", "precision", "hardware")}
    asked = own.Asked(args.request, args.no_thinking, args.held)
    key = os.environ.get(KEY)
    return own.main(
        own.Run(args.url, args.served, args.file, facts, args.out, asked, args.at_once, args.minutes, key)
    )


def _rehearse(args: argparse.Namespace) -> int:
    return rehearse.main(args.keep)


RUN: Mapping[str, Callable[[argparse.Namespace], int]] = {
    "guard": _guard, "fetch": _fetch, "voices": _voices, "model": _model, "decide": _decide,
    "rehearse": _rehearse, "gate": _gate, "scores": _scores, "own": _own,
    "errands": _errands,
}  # fmt: skip


def run(args: argparse.Namespace) -> int:
    """Runs one of these commands and returns the exit code."""
    try:
        return RUN[args.command](args)
    except KeyboardInterrupt:
        print("bench: stopped. What was measured is kept, and the same command goes on", file=sys.stderr)
        return 130
