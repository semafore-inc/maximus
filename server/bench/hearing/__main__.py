"""How well the installed recognisers hear you. In the folder ``server``:

    PYTHONPATH=src .build/voice/venv/bin/python -m bench.hearing record
    PYTHONPATH=src .build/voice/venv/bin/python -m bench.hearing compare

``record`` shows 20 sentences to read out and records them with the microphone. ``compare`` plays them to
each installed recogniser and prints the mistakes and the delays side by side. The recordings stay on this
computer, in ~/.local/share/maximus/recordings. A WAV file of your own can go there too, with a text file of
the same name that says what is said in it. ``made-up`` tries the tool with a made-up voice, and
``sentences`` lists the sentences.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from maximus_server.recognisers import RecogniserError
from maximus_server.settings import BadSettings

from . import engines, folder, made_up, record
from .engines import hear_with
from .play import Heard
from .sentences import LINES
from .table import report


def _compare(where: Path, only: Sequence[str], fast: bool) -> None:
    clips, there = folder.load(where), engines.installed()
    for name in only:
        if name not in there:
            raise ValueError(f"{name} is not installed. voice-on-mac/get.sh {name} gets it")
    chosen = [name for name in there if not only or name in only]
    if not chosen:
        raise ValueError("no recogniser is installed. voice-on-mac.sh gets the first one")
    found: dict[str, list[Heard]] = {}
    for name in chosen:
        print(f"{name} hears {len(clips)} recordings", file=sys.stderr)
        found = {**found, name: asyncio.run(hear_with(name, clips, fast))}
    print(report(clips, found, synthetic=folder.is_synthetic(where)))


def _arguments(given: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m bench.hearing",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("do", choices=("sentences", "record", "compare", "made-up"))
    parser.add_argument("--folder", type=Path, help="where the recordings are")
    parser.add_argument("--only", default="", help=f"some of {','.join(engines.CHOICES)}")
    parser.add_argument(
        "--fast", action="store_true", help="do not wait as long as you spoke. Shows no delays"
    )
    parser.add_argument("--again", action="store_true", help="record sentences that are there already")
    parser.add_argument("--device", default="default", help="the microphone, as ffmpeg calls it")
    return parser.parse_args(given)


def main(given: Sequence[str] | None = None) -> int:
    """Runs one command."""
    asked = _arguments(given)
    usual = folder.DEFAULT.with_name("recordings-made-up") if asked.do == "made-up" else folder.DEFAULT
    try:
        where = folder.outside(asked.folder or usual)
        if asked.do == "sentences":
            print("\n".join(line.text for line in LINES))
        elif asked.do == "record":
            if folder.is_synthetic(where):
                raise ValueError(f"{where} has a made-up voice. Choose another --folder")
            kept = record.all_lines(LINES, where, device=asked.device, again=asked.again)
            print(f"\n{kept} recorded. They are in {where}, and nowhere else.")
        elif asked.do == "made-up":
            if where.exists() and any(where.glob("*.wav")) and not folder.is_synthetic(where):
                raise ValueError(f"{where} has real recordings. Choose another --folder")
            print(f"{made_up.make(where)} made. compare --folder {where} plays them")
        else:
            _compare(where, [name for name in asked.only.split(",") if name], asked.fast)
    except (ValueError, OSError, BadSettings, RecogniserError, subprocess.CalledProcessError) as fault:
        print(f"bench.hearing: {fault}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
