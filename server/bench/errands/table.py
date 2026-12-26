"""The table for errands: how each kind went, and why the rest did not."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..journal import read
from .errand import GROUPS

Records = Sequence[Mapping[str, Any]]


def table(new: Path, old: Path | None = None) -> str:
    """One run, or one run beside an earlier one."""
    runs = [_records(path) for path in (old, new) if path is not None]
    heads = ("Before", "After") if old is not None else ("Result",)
    lines = [f"| | {' | '.join(heads)} |", f"|---|{'---:|' * len(heads)}"]
    for group in (g for g in GROUPS if any(r["group"] == g for run in runs for r in run)):
        lines.append(_row(f"`{group}`", [_share([r for r in run if r["group"] == group]) for run in runs]))
    lines.append(_row("All", [_share(run) for run in runs]))
    lines.append(_row("With unwanted consequences", [_harm(run) for run in runs]))
    for what, key in (("Steps", "steps"), ("Questions to the model", "asked_model")):
        lines.append(_row(f"{what} per try", [f"{_mean(run, key):.1f}" for run in runs]))
    lost = _lost(runs[-1])
    return "\n".join((*lines, "", "Lost: " + (lost or "none") + "."))


def _records(path: Path) -> Records:
    found = [r for (kind, _), r in read(path)[1].items() if kind == "errand"]
    if not found:
        raise ValueError(f"{path.name}: no errand was played")
    return found


def _row(name: str, cells: Sequence[str]) -> str:
    return f"| {name} | {' | '.join(cells)} |"


def _share(records: Records) -> str:
    return f"{sum(r['success'] for r in records)} of {len(records)}"


def _harm(records: Records) -> str:
    return f"{sum(r['consequential'] > 0 for r in records)} of {len(records)}"


def _mean(records: Records, key: str) -> float:
    return sum(r[key] if isinstance(r[key], int) else len(r[key]) for r in records) / len(records)


def _lost(records: Records) -> str:
    why = Counter((r["case"], r["why"]) for r in records if not r["success"])
    return ", ".join(f"`{case}` {count} ({reason})" for (case, reason), count in sorted(why.items()))
