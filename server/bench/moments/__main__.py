"""``python -m bench.moments``: how long a person waits for the first step, the next one, and for a stop.

The real session runs against made-up speech, programs, connections and a made-up model that is always right.
The clock jumps ahead, so this takes about ten seconds, costs nothing, and gives the same numbers every time.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path

from maximus_server.testing.virtual import run_virtual

from .conditions import CONDITIONS
from .play import Try, play
from .requests import REQUESTS, STOPPED
from .results import compared, ranges, sooner, table

FORMAT = 3
TRIES = 30  #: Of each request.
#: Only one request is stopped, so it is made more often. Below 72 times, the slow end is not known at all.
STOPS = 3


def run(names: Sequence[str], tries: int, voice_hold: float = 0.0) -> dict[str, list[Try]]:
    """Every request ``tries`` times under each of these conditions."""
    held = {name: replace(CONDITIONS[name], voice_hold=voice_hold) for name in names}
    return {
        name: [
            run_virtual(play(request, held[name], seed, name))
            for request in (*REQUESTS, STOPPED)
            for seed in range(tries * STOPS if request is STOPPED else tries)
        ]
        for name in names
    }


def _setting(tries: int, voice_hold: float) -> dict[str, object]:
    """What two runs must have in common, or the difference between them says nothing about the servers."""
    return {"tries": tries, "voice_hold": voice_hold, "requests": [r.name for r in (*REQUESTS, STOPPED)]}


def _kept(path: Path, setting: Mapping[str, object]) -> dict[str, list[Try]]:
    kept = json.loads(path.read_text())
    if kept.get("format") != FORMAT:
        raise SystemExit(f"{path} was written by another version of this benchmark")
    other = [name for name, value in setting.items() if kept["setting"].get(name) != value]
    if other:
        name = other[0]
        raise SystemExit(
            f"{path} has other {name}: {kept['setting'].get(name)}, and this run has {setting[name]}"
        )
    groups: dict[str, list[Try]] = {}
    for one in kept["tries"]:
        how = Try(**{**one, "react_ms": tuple(one["react_ms"])})
        groups.setdefault(how.conditions, []).append(how)
    return groups


def _keep(path: Path, groups: Mapping[str, Sequence[Try]], setting: Mapping[str, object]) -> None:
    tries = [asdict(one) for group in groups.values() for one in group]
    path.write_text(json.dumps({"format": FORMAT, "setting": setting, "tries": tries}, indent=1) + "\n")


def main(argv: Sequence[str] | None = None) -> None:
    """Prints the tables."""
    parser = argparse.ArgumentParser(prog="python -m bench.moments", description=__doc__)
    parser.add_argument("--only", action="append", choices=list(CONDITIONS), help="only these conditions")
    parser.add_argument("--tries", type=int, default=TRIES, help="how often each request is made")
    parser.add_argument("--out", type=Path, help="keep every try in this file")
    parser.add_argument("--against", type=Path, help="compare with the tries in this file")
    parser.add_argument(
        "--voice-hold", type=float, default=0.0, metavar="S",
        help="the made-up device holds a step for so many seconds after a new voice began",
    )  # fmt: skip
    args = parser.parse_args(argv)
    tries, voice_hold = max(1, args.tries), max(0.0, args.voice_hold)
    setting = _setting(tries, voice_hold)
    before = _kept(args.against, setting) if args.against else None
    groups = run(args.only or list(CONDITIONS), tries, voice_hold)
    print(f"{table(groups)}\n\n{ranges(groups)}")
    if before is not None:
        print(f"\n{compared(before, groups)}\n\n{sooner(before, groups)}")
    if args.out is not None:
        _keep(args.out, groups, setting)


if __name__ == "__main__":
    main()
