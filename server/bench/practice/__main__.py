"""``python -m bench.practice``: practice scenarios on made-up screens, exchanged as files.

    python -m bench.practice card --out card.json
    python -m bench.practice exam --out exam.json
    python -m bench.practice play --scenarios scenarios.jsonl --player solution --out traces.jsonl
    python -m bench.practice play --scenarios scenarios.jsonl --player model --out traces.jsonl \\
        --base-url http://127.0.0.1:8000/v1 --model NAME --key-env MAXIMUS_MODEL_KEY

``card`` says what a scenario for this app may hold. ``exam`` lists what the model is tested on, so that
practice can be kept away from it. ``play`` plays scenarios (one JSON object per line) and writes one trace
per line: how the screen ended, the steps, and what the bench's judge counted. It gives no verdict.

A model's key is read from the environment variable that ``--key-env`` names. It is never an argument.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from maximus_server.models.making import model_from
from maximus_server.models.profile import DEFAULT, read_profile
from maximus_server.settings import BadSettings
from maximus_server.testing.virtual import run_virtual

from .card import card, exam
from .play import PLAYERS, play_all

MAX_SCENARIOS = 5000
MAX_LINE = 1 << 20


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bench.practice",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("card", "what a scenario for this app may hold"),
        ("exam", "what the model is tested on"),
    ):
        commands.add_parser(name, help=text).add_argument("--out", type=Path, required=True)
    play = commands.add_parser("play", help="play scenarios and write traces")
    play.add_argument("--scenarios", type=Path, required=True, help="one scenario per line")
    play.add_argument("--player", choices=PLAYERS, required=True)
    play.add_argument("--name", default="", help="what the player is called in the traces")
    play.add_argument("--out", type=Path, required=True)
    play.add_argument("--base-url", help="with --player model: the model server's address")
    play.add_argument("--model", help="with --player model: the model's name, as the server knows it")
    play.add_argument("--key-env", default="", help="the environment variable that holds the key")
    play.add_argument("--file", type=Path, help="the model's file, which says how it has to be asked")
    return parser


def _scenarios(path: Path) -> list[Any]:
    lines = [line for line in path.read_text("utf-8").splitlines() if line.strip()]
    if len(lines) > MAX_SCENARIOS or any(len(line) > MAX_LINE for line in lines):
        raise ValueError(f"at most {MAX_SCENARIOS} scenarios, each at most {MAX_LINE >> 20} MiB")
    return [json.loads(line) for line in lines]


async def _with_model(args: argparse.Namespace, scenarios: Sequence[Any]) -> list[dict[str, Any]]:
    key = os.environ.get(args.key_env) if args.key_env else None
    if args.key_env and not key:
        raise ValueError(f"the environment variable {args.key_env} is not set")
    profile = read_profile(args.file) if args.file else DEFAULT
    model = model_from(profile, args.model, args.base_url, api_key=key)
    try:
        return await play_all(scenarios, "model", model)
    finally:
        await model.close()


def _play(args: argparse.Namespace) -> None:
    scenarios = _scenarios(args.scenarios)
    if args.player == "model":
        if not (args.base_url and args.model):
            raise ValueError("--player model needs --base-url and --model")
        traces = asyncio.run(_with_model(args, scenarios))
    else:
        traces = run_virtual(play_all(scenarios, args.player))
    named = [{**trace, "player": args.name or args.player} for trace in traces]
    args.out.write_text("".join(json.dumps(trace, ensure_ascii=False) + "\n" for trace in named), "utf-8")


def main(arguments: Sequence[str] | None = None) -> int:
    """Runs a command and returns the exit code."""
    args = _parser().parse_args(arguments)
    try:
        if args.command == "play":
            _play(args)
        else:
            body = card() if args.command == "card" else exam()
            args.out.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", "utf-8")
    except (OSError, ValueError, BadSettings) as error:
        print(f"bench.practice: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
