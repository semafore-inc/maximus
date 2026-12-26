"""``python -m bench.speech ws://127.0.0.1:PORT --voices FOLDER``: how soon a recogniser shows what is said.

The recogniser has to run already. It hears made-up voices as fast as they are spoken, one after the other,
so this takes as long as they speak. Do not run it on a computer whose recogniser somebody is using.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Iterable, Sequence
from pathlib import Path

from ..report import percentile
from . import voices
from .hear import PROTOCOLS
from .listen import ListenResult, listen, summary


def _line(title: str, times: Iterable[float | None]) -> str:
    found = [float("inf") if t is None else t for t in times]
    shown = [percentile(found, share) for share in (0.5, 0.95)]
    cells = ("–" if t is None else "never" if t == float("inf") else f"{t:.0f}" for t in shown)
    return f"| {title} | {' | '.join(cells)} | {len(found)} |"


def table(results: Sequence[ListenResult]) -> str:
    """Quiet and noisy speech apart, as Markdown."""
    lines, below = ["| ms | p50 | p95 | n |", "|---|---:|---:|---:|"], []
    for name, noisy in (("quiet", False), ("noisy", True)):
        some = [r for r in results if r.said and r.noisy == noisy]
        if not some:
            continue
        lines += [
            _line(f"First sound to first text, {name}", (r.first_ms for r in some)),
            _line(f"End of a word to its text, {name}", (t for r in some for t in r.word_ms)),
            _line(f"End of the sound to the final text, {name}", (r.final_ms for r in some)),
        ]
        counts = summary(some)
        wrong = counts["word_errors"] or 0
        below.append(
            f"In {name} speech, {wrong:.1%} of the words were wrong. {counts['errors']} clips failed."
        )
    return "\n".join([*lines, "", *below])


async def measure(
    url: str, protocol: str, model: str, folder: Path, *, repeats: int, only: Sequence[str] = ()
) -> None:
    """Plays the English clips and prints the times."""
    recogniser = PROTOCOLS[protocol](model, url)
    clips = [c for c in voices.load(folder) if c.lang == "en" and (not only or c.name in only)]
    results = [
        await listen(clip, folder, recogniser, repeat=repeat) for repeat in range(repeats) for clip in clips
    ]
    print(table(results))


def main(argv: Sequence[str] | None = None) -> None:
    """See the module text."""
    parser = argparse.ArgumentParser(prog="python -m bench.speech", description=__doc__)
    parser.add_argument("url", help="such as ws://127.0.0.1:8080")
    parser.add_argument("--voices", type=Path, required=True, help="a folder that bench.speech.voices made")
    parser.add_argument("--protocol", choices=sorted(PROTOCOLS), default="nemo-realtime")
    parser.add_argument("--model", default="", help="the model's name, if the recogniser wants to know it")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--clip", action="append", default=[], help="only this clip")
    args = parser.parse_args(argv)
    asyncio.run(
        measure(args.url, args.protocol, args.model, args.voices, repeats=args.repeats, only=args.clip)
    )


if __name__ == "__main__":
    main()
