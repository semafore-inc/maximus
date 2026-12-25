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
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from maximus_server.models.making import model_from
from maximus_server.models.profile import DEFAULT, read_profile
from maximus_server.settings import BadSettings

from .card import card, exam
from .play import PLAYERS, play_each, play_scripted, unplayed

MAX_SCENARIOS = 5000
MAX_LINE = 1 << 20
MAX_FILE = 64 << 20
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bench.practice",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("card", "what a scenario for this app may hold"),
        ("exam", "what the model is tested on"),
    ):
        commands.add_parser(name, help=text).add_argument("--out", type=Path, required=True)
    play = commands.add_parser("play", help="play scenarios and write traces", allow_abbrev=False)
    play.add_argument("--scenarios", type=Path, required=True, help="one scenario per line")
    play.add_argument("--player", choices=PLAYERS, required=True)
    play.add_argument("--name", default="", help="what the player is called in the traces")
    play.add_argument("--out", type=Path, required=True)
    play.add_argument("--base-url", help="with --player model: the model server's address")
    play.add_argument("--model", help="with --player model: the model's name, as the server knows it")
    play.add_argument("--key-env", default="", help="the environment variable that holds the key")
    play.add_argument("--file", type=Path, help="the model's file, which says how it has to be asked")
    play.add_argument("--token-limit", type=int, help="with --player model: the most tokens it may use")
    return parser


class _Unread:
    """A line of the file that is no scenario. It still gets a trace, so no line goes missing."""

    def __init__(self, why: str) -> None:
        self.why = why


def _scenarios(path: Path) -> list[Any]:
    """One entry for each line of the file, read or not. Only a line feed ends a line."""
    if path.stat().st_size > MAX_FILE:
        raise ValueError(f"the file of scenarios is too large: at most {MAX_FILE >> 20} MiB")
    lines = [line for line in path.read_bytes().split(b"\n") if line.strip()]
    if len(lines) > MAX_SCENARIOS:
        raise ValueError(f"at most {MAX_SCENARIOS} scenarios in one file")
    return [_scenario(line) for line in lines]


def _scenario(line: bytes) -> Any:
    if len(line) > MAX_LINE:
        return _Unread(f"a scenario is at most {MAX_LINE >> 20} MiB")
    try:
        return json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        return _Unread("the line is not JSON")


def _key(name: str) -> str | None:
    """The key in the variable of this name. Nothing that was given is repeated: it might be the key."""
    if not name:
        return None
    if not _VARIABLE.fullmatch(name):
        raise ValueError("--key-env takes the name of an environment variable, never the key")
    key = os.environ.get(name)
    if not key:
        raise ValueError(f"the environment variable {name} is not set")
    return key


def _write(out: Any, trace: dict[str, Any], name: str) -> None:
    # ASCII only, so that nothing a model wrote can make the file unwritable; and at once, so that a play
    # that is stopped keeps what it has.
    out.write(json.dumps({**trace, "player": name}) + "\n")
    out.flush()


async def _with_model(args: argparse.Namespace, scenarios: Sequence[Any], out: Any, name: str) -> None:
    profile = read_profile(args.file) if args.file else DEFAULT
    model = model_from(profile, args.model, args.base_url, api_key=_key(args.key_env))
    try:
        unread = {n: entry for n, entry in enumerate(scenarios) if isinstance(entry, _Unread)}
        read = [entry for entry in scenarios if not isinstance(entry, _Unread)]
        played = play_each(read, "model", model, args.token_limit)
        for n in range(len(scenarios)):
            trace = unplayed(None, "model", unread[n].why) if n in unread else await anext(played)
            _write(out, trace, name)
    finally:
        await model.close()


def _play(args: argparse.Namespace) -> None:
    scenarios = _scenarios(args.scenarios)
    name = args.name or args.player
    if args.player == "model":
        if not (args.base_url and args.model):
            raise ValueError("--player model needs --base-url and --model")
        if args.token_limit is not None and args.token_limit < 1:
            raise ValueError("--token-limit is at least 1")
        _key(args.key_env)  # before the file of traces is touched
    elif args.token_limit is not None:
        raise ValueError("--token-limit goes with --player model: no other player uses tokens")
    with args.out.open("w", encoding="ascii") as out:
        if args.player == "model":
            asyncio.run(_with_model(args, scenarios, out, name))
            return
        for entry in scenarios:
            if isinstance(entry, _Unread):
                _write(out, unplayed(None, args.player, entry.why), name)
                continue
            for trace in play_scripted([entry], args.player):
                _write(out, trace, name)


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
