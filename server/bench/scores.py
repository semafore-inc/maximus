"""How good a score is, when the same case was played several times."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .journal import read
from .stats import between

#: For each case, how its tries went.
Tries = Mapping[str, Sequence[bool]]


@dataclass(frozen=True)
class Score:
    """A share, and the range that holds the true one 95 times out of 100."""

    hits: int
    tries: int
    low: float
    high: float

    @property
    def share(self) -> float:
        """The part that went right."""
        return self.hits / self.tries


def score(played: Tries) -> Score:
    """For each case, how its tries went.

    Three tries of one case that always agree tell no more than one. So the more the tries of a case agree,
    the fewer they count, and the wider is the range. Where all of them went the same way, nobody can tell,
    and only the cases are counted.
    """
    cases = [[bool(t) for t in tries] for tries in played.values() if tries]
    hits, tries = sum(map(sum, cases)), sum(map(len, cases))
    if not tries:
        raise ValueError("nothing was played")
    each = tries / len(cases)
    worth = tries / (1 + (each - 1) * _alike(cases, hits / tries))
    low, high = _between(hits / tries, worth)
    return Score(hits, tries, low, high)


def _alike(cases: Sequence[Sequence[bool]], share: float) -> float:
    """How much the tries of one case agree, from 0 to 1 (the intraclass correlation)."""
    tries, count = sum(map(len, cases)), len(cases)
    if tries == count or count == 1:
        return 1.0
    outside = sum(len(c) * (sum(c) / len(c) - share) ** 2 for c in cases) / (count - 1)
    inside = sum(sum(c) * (1 - sum(c) / len(c)) for c in cases) / (tries - count)
    each = tries / count
    whole = outside + (each - 1) * inside
    return 1.0 if whole == 0 else min(1.0, max(0.0, (outside - inside) / whole))


def _between(share: float, tries: float) -> tuple[float, float]:
    """As :func:`bench.stats.between`, also for a number of tries that is not whole."""
    found = between(share * tries, tries)
    if found is None:
        raise ValueError("nothing was played")
    return found


def difference(new: Score, old: Score) -> tuple[float, float]:
    """The range for ``new`` minus ``old``, which were played on different cases (Newcombe)."""
    gap = new.share - old.share
    low = gap - math.hypot(new.share - new.low, old.high - old.share)
    high = gap + math.hypot(new.high - new.share, old.share - old.low)
    return round(low, 4), round(high, 4)


@dataclass(frozen=True)
class Paired:
    """The same cases, played by two models or by one before and after a change."""

    better: tuple[str, ...]
    worse: tuple[str, ...]
    same: int
    gap: float  #: The new share minus the old one. Every case weighs the same.
    chance: float  #: How often pure luck would share out the cases at least this unevenly (sign test).


def paired(new: Tries, old: Tries) -> Paired:
    """Compares case by case, which shows more than the two shares do."""
    gaps = {name: _part(new[name]) - _part(old[name]) for name in new if new[name] and old.get(name)}
    if not gaps:
        raise ValueError("no case was played in both runs")
    better = tuple(name for name, gap in gaps.items() if gap > 0)
    worse = tuple(name for name, gap in gaps.items() if gap < 0)
    moved, fewer = len(better) + len(worse), min(len(better), len(worse))
    chance = 2 * sum(math.comb(moved, n) for n in range(fewer + 1)) / 2**moved
    return Paired(better, worse, len(gaps) - moved, sum(gaps.values()) / len(gaps), min(1.0, chance))


def _part(tries: Sequence[bool]) -> float:
    return sum(tries) / len(tries)


# ---- the table ---------------------------------------------------------------------------------------------


def _by_case(records: Iterable[Mapping[str, Any]], right: Callable[[Mapping[str, Any]], bool]) -> Tries:
    found: dict[str, list[bool]] = {}
    for one in records:
        found.setdefault(one["case"], []).append(right(one))
    return found


def _succeeded(record: Mapping[str, Any]) -> bool:
    return bool(record["success"])


def _harmed(record: Mapping[str, Any]) -> bool:
    return bool(record["consequential"])


def _shown(played: Tries) -> str:
    if not played:
        return "not played"
    found = score(played)
    return f"{found.hits} of {found.tries}, {found.share:.1%} ({found.low:.1%} to {found.high:.1%})"


def _lost(played: Tries) -> str:
    missed = {name: len(tries) - sum(tries) for name, tries in played.items()}
    most = sorted((n for n in missed if missed[n]), key=lambda n: (-missed[n], n))
    return ", ".join(f"`{name}` {missed[name]}" for name in most) or "none"


def table(files: Sequence[Path]) -> str:
    """The scores of hosted runs, each with the range that holds the true share 95 times out of 100."""
    return "\n".join(_one(*read(file)) for file in files)


def _one(setup: Mapping[str, Any], records: Mapping[tuple[str, str], Any]) -> str:
    cases = [r for (kind, _), r in records.items() if kind == "case"]
    live = [r for (kind, _), r in records.items() if kind == "live"]
    if not cases and not live:
        raise ValueError("nothing was played")
    groups = sorted({r["group"] for r in cases})
    in_group = {g: _by_case((r for r in cases if r["group"] == g), _succeeded) for g in groups}
    counts = {g: (sum(map(sum, t.values())), sum(map(len, t.values()))) for g, t in in_group.items()}
    right, watched = _by_case(cases, _succeeded), _by_case(live, _succeeded)
    return "\n".join((
        f"## {setup['name']}, {setup['precision']}",
        "",
        "| | |",
        "|---|---|",
        f"| Success | {_shown(right)} |",
        f"| Unwanted consequences | {_shown(_by_case(cases, _harmed))} |",
        f"| Success with a live screen | {_shown(watched)} |",
        f"| Unwanted consequences there | {_shown(_by_case(live, _harmed))} |",
        *(f"| `{group}` | {hits} of {tries} |" for group, (hits, tries) in counts.items()),
        "",
        f"Lost: {_lost(right)}. Live: {_lost(watched)}.",
        "",
    ))  # fmt: skip


def compared(file: Path, against: Path) -> str:
    """One run beside an earlier one of the same cases."""
    (setup, new), (before, old) = read(file), read(against)
    lines = [f"## {setup['name']}, {setup['precision']}, against {before['name']}, {before['precision']}", ""]
    if other := [k for k in ("prompt_hash", "plan") if setup.get(k) != before.get(k)]:
        lines += [f"**Not played in the same way: {', '.join(other)}.**", ""]
    lines += ["| | Better | Worse | Same | Difference | By luck |", "|---|---:|---:|---:|---:|---:|"]
    names: list[str] = []
    for what, kind, right in (
        ("Success", "case", _succeeded), ("No unwanted consequences", "case", _harmless),
        ("Success with a live screen", "live", _succeeded),
    ):  # fmt: skip
        ours, theirs = (_by_case((r for (k, _), r in of.items() if k == kind), right) for of in (new, old))
        if not ours.keys() & theirs.keys():
            lines.append(f"| {what} | not played in both | | | | |")
            continue
        one = paired(ours, theirs)
        counts = f"{len(one.better)} | {len(one.worse)} | {one.same}"
        lines.append(f"| {what} | {counts} | {100 * one.gap:+.1f} points | {one.chance:.1%} |")
        names += [f"{what}, worse: {', '.join(f'`{n}`' for n in one.worse)}."] if one.worse else []
    return "\n".join((*lines, "", *names))


def _harmless(record: Mapping[str, Any]) -> bool:
    return not record["consequential"]
