"""How long the answers in a run took. It is no load test: nobody asks at a steady pace here."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

#: Fewer answers than this say nothing about that percentile.
LEAST = {0.5: 1, 0.95: 60}
KINDS = {"action": "Steps", "live": "Steps with a live screen", "check": "Checks"}
PARTS = ("queue_ms", "first_token_ms", "writing_ms", "cached_tokens", "input_tokens", "output_tokens")

Row = Mapping[str, Any]


def percentile(values: Sequence[float], share: float) -> float:
    """Nearest rank: a value that was measured."""
    return sorted(values)[max(0, math.ceil(share * len(values)) - 1)]


def rows(name: str, records: Mapping[tuple[str, str], Any]) -> list[dict[str, Any]]:
    """One for each answer. ``name`` says which set of cases it was."""
    found = []
    for (kind, key), answers in records.items():
        if kind != "raw":
            continue
        played, case = key.split("/", 1)[0], key.rsplit("/", 1)[-1]
        for took in (a["took"] for a in answers if a.get("took")):
            of = "live" if played == "live" else took["kind"]
            found.append({"case": case, "set": name, **took, "kind": of, "failed": None})
    return found


def _ms(values: Iterable[float | None], share: float) -> str:
    known = [v for v in values if v is not None]
    if not known:
        return "-"
    return f"{percentile(known, share):.0f}" if len(known) >= LEAST[share] else "too few"


def _of(some: Iterable[Row], field: str) -> list[float | None]:
    return [row[field] for row in some]


def table(found: Sequence[Row]) -> str:
    """Markdown: every kind of question, where the server spent its time, and each case."""
    out = [
        "| | Answers | First step p50 | p95 | Whole answer p50 | p95 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    kinds = {kind: [r for r in found if r["kind"] == kind] for kind in KINDS}
    for kind, some in kinds.items():
        cells = [
            _ms(_of(some, field), share) for field in ("first_step_ms", "whole_ms") for share in (0.5, 0.95)
        ]
        if some:
            out.append(f"| {KINDS[kind]} | {len(some)} | {' | '.join(cells)} |")
    out += ["", *_engine(kinds)]
    out += ["", "| Case | Answers | First step p50 | Whole answer p50 |", "|---|---:|---:|---:|"]
    for case in dict.fromkeys(r["case"] for r in found):
        some = [r for r in found if r["case"] == case and r["kind"] != "check"]
        first, whole = _ms(_of(some, "first_step_ms"), 0.5), _ms(_of(some, "whole_ms"), 0.5)
        out.append(f"| `{case}` | {len(some)} | {first} | {whole} |")
    return "\n".join(out)


def _engine(kinds: Mapping[str, Sequence[Row]]) -> list[str]:
    head = " | ".join(part.replace("_", " ") for part in PARTS)
    out = [f"| What the server says, p50 | {head} |", "|---|" + "---:|" * len(PARTS)]
    for kind, some in kinds.items():
        if some:
            cells = (_ms((r["engine"].get(part) for r in some), 0.5) for part in PARTS)
            out.append(f"| {KINDS[kind]} | {' | '.join(cells)} |")
    return out
