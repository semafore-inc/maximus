"""Turns case results into a results file, and results files into a comparison."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .run import CaseResult, as_dict

FORMAT = 2


def percentile(values: Sequence[float], share: float) -> float | None:
    """The smallest value that at least ``share`` of the values do not exceed (nearest rank)."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def _spread(values: Iterable[float | None]) -> dict[str, float | int | None]:
    """The middle and the slow end. Something that never happened is slower than everything that did."""
    all_of_them = [math.inf if v is None else v for v in values]
    p50, p95 = percentile(all_of_them, 0.5), percentile(all_of_them, 0.95)
    return {
        "p50": None if p50 == math.inf else p50,
        "p95": None if p95 == math.inf else p95,
        "n": len(all_of_them),
        "never": all_of_them.count(math.inf),
    }


def _share(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def summary(results: Sequence[CaseResult]) -> dict[str, Any]:
    """The numbers to compare. Times are in milliseconds.

    A failed case still counts in the times, and a right step that never came counts as the slowest of all.
    Leaving them out would make a careless model look fast.
    """
    lines = sum(r.lines + r.dropped for r in results)
    steps = sum(len(r.steps) for r in results)
    return {
        "cases": len(results),
        "success": _share(sum(r.success for r in results), len(results)),
        "success_by_group": {
            group: _share(sum(r.success for r in results if r.group == group), count)
            for group, count in _groups(results).items()
        },
        "first_action_ms": _spread(r.first_action_ms for r in results if r.asked),
        "action_ms": _spread(t for r in results for t in r.action_ms),
        "correction_ms": _spread(r.correction_ms for r in results if r.changes),
        "first_text_ms": _spread(t for r in results for t in r.first_text_ms),
        "before_the_end": _share(sum(r.before_the_end for r in results), len(results)),
        "steps": steps,
        "wrong_actions": sum(r.wrong_actions for r in results),
        "wrong_proposals": sum(r.wrong_proposals for r in results),
        "missed": sum(r.missed for r in results),
        "blocked": sum(r.blocked for r in results),
        "unasked": sum(r.unasked for r in results),
        "lines": lines,
        "dropped": sum(r.dropped for r in results),
        "dropped_share": _share(sum(r.dropped for r in results), lines),
        "model_errors": sum(r.model_errors for r in results),
        "answers_with_thinking": sum(r.thought for r in results),
        "prompt_tokens": sum(r.prompt_tokens for r in results),
        "cached_share": _share(sum(r.cached_tokens for r in results), sum(r.prompt_tokens for r in results)),
        "output_tokens": sum(r.output_tokens for r in results),
    }


def _groups(results: Sequence[CaseResult]) -> dict[str, int]:
    names = dict.fromkeys(r.group for r in results)
    return {name: sum(r.group == name for r in results) for name in names}


def document(setup: Mapping[str, Any], results: Sequence[CaseResult]) -> dict[str, Any]:
    """A whole results file: how it was measured, the summary, and every case."""
    return {
        "format": FORMAT,
        "setup": dict(setup),
        "summary": summary(results),
        "results": [as_dict(r) for r in results],
    }


def write(path: Path, content: Mapping[str, Any]) -> None:
    """Writes a results file. An older one is never overwritten."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        json.dump(content, file, indent=1)
        file.write("\n")


def read(path: Path) -> dict[str, Any]:
    """Reads a results file."""
    content = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(content, dict) or content.get("format") != FORMAT:
        raise ValueError(f"{path} is not a results file of format {FORMAT}")
    return content


# ---- comparison --------------------------------------------------------------------------------

#: What must be the same for two results to say something about the models.
SAME = (
    "complete",
    "cases",
    "cases_hash",
    "prompt_hash",
    "maximus",
    "hardware",
    "server",
    "precision",
    "sampling",
    "repeats",
    "options",
    "versions",
    "client",
    "clock",
)


def _ms(name: str) -> Callable[[Mapping[str, Any]], str]:
    def cell(s: Mapping[str, Any]) -> str:
        spread = s[name]
        if not spread["n"]:
            return "none"
        shown = ["never" if spread[p] is None else f"{spread[p]:.0f}" for p in ("p50", "p95")]
        missing = f" ({spread['never']} of {spread['n']} never)" if spread["never"] else ""
        return " / ".join(shown) + missing

    return cell


def _percent(name: str) -> Callable[[Mapping[str, Any]], str]:
    return lambda s: "unknown" if s[name] is None else f"{s[name] * 100:.0f}%"


ROWS: tuple[tuple[str, Callable[[Mapping[str, Any]], str]], ...] = (
    ("Success", _percent("success")),
    ("First right action, ms, p50 / p95", _ms("first_action_ms")),
    ("Time per action, ms, p50 / p95", _ms("action_ms")),
    ("Correction to the corrected action, ms, p50 / p95", _ms("correction_ms")),
    ("First text, ms, p50 / p95", _ms("first_text_ms")),
    ("Started before the sentence ended", _percent("before_the_end")),
    ("Wrong actions", lambda s: f"{s['wrong_actions']} of {s['steps']}"),
    ("Wrong proposals, also those held back", lambda s: str(s["wrong_proposals"])),
    ("Missed the control", lambda s: f"{s['missed']} of {s['steps']}"),
    ("Dropped lines", lambda s: f"{s['dropped']} of {s['lines']}"),
    ("Blocked by the server", lambda s: str(s["blocked"])),
    ("Model errors", lambda s: str(s["model_errors"])),
    ("Answers with thinking", lambda s: str(s["answers_with_thinking"])),
    ("Prompt read from cache", _percent("cached_share")),
)


def compare(documents: Sequence[Mapping[str, Any]]) -> str:
    """A Markdown table, with a warning for everything that was not the same."""
    names = [d["setup"]["name"] for d in documents]
    out = [_row(["", *names]), _row(["---"] * (len(names) + 1))]
    out += [_row([title, *(cell(d["summary"]) for d in documents)]) for title, cell in ROWS]
    groups = dict.fromkeys(g for d in documents for g in d["summary"]["success_by_group"])
    for group in groups:
        shares = [d["summary"]["success_by_group"].get(group) for d in documents]
        out.append(
            _row([f"Success: {group}", *("not run" if s is None else f"{s * 100:.0f}%" for s in shares)])
        )
    out.append("")
    out += [f"- {d['setup']['name']}: {_origin(d['setup'])}" for d in documents]
    different = [key for key in SAME if len({json.dumps(d["setup"].get(key)) for d in documents}) > 1]
    if different:
        out += ["", f"**Not a fair comparison.** These were not the same: {', '.join(different)}."]
    if any(d["setup"]["fake"] for d in documents):
        out += [
            "",
            "**Fake model.** This shows that the test works. It says nothing about any model.",
        ]
    return "\n".join(out) + "\n"


def _origin(setup: Mapping[str, Any]) -> str:
    known = ("model", "revision", "precision", "hardware", "server", "maximus")
    return ", ".join(f"{key} {setup[key]}" for key in known if setup.get(key))


def _row(cells: Iterable[str]) -> str:
    return f"| {' | '.join(cells)} |"
