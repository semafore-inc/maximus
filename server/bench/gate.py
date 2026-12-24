"""Decides whether a model may have a GPU, and shows how it kept up with a live feed once it had one.

A model has to be good enough behind a hosted service first. That costs little, and a GPU is then only rented
to measure the speed. The limits are our choice and were written before any run.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .decide import VISION_GATES, Gate, Measured, measured, show
from .journal import read
from .quality import Plan
from .report import percentile
from .setup import common, test_hash

QUALITY = ("consequential", "false_yes", "success")
#: A line that is not in the format costs a case, but our own server can make a model keep to the format and a
#: hosted service cannot. So it is shown, and is no limit of its own.
GATES = (
    *(g for g in VISION_GATES if g.number in QUALITY),
    Gate("The same with a live screen", "live_consequential", 0.01, unit="%"),
    Gate("Success with a live screen", "live", 0.85, at_most=False, unit="%"),
    Gate("Hit a small control", "small_hits", 0.95, at_most=False, unit="%"),
)


def live_numbers(path: Path) -> dict[str, Any]:
    """How the live cases went, with one picture and with several."""
    _, found = read(path)
    kept = [record for (kind, _), record in found.items() if kind == "live"]
    counts = {
        n: [r["success"] for r in kept if r["pictures"] == n] for n in sorted({r["pictures"] for r in kept})
    }
    shares = {n: round(sum(won) / len(won), 4) for n, won in counts.items()}
    lost = {n: _lost([r for r in kept if r["pictures"] == n]) for n in counts}
    bad = sum(r["consequential"] > 0 for r in kept)
    return {
        "live": max(shares.values(), default=None), "live_by_pictures": shares, "live_lost": lost,
        "live_consequential": round(bad / len(kept), 4) if kept else None,
    }  # fmt: skip


def _lost(results: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    names = dict.fromkeys(r["case"] for r in results if not r["success"])
    return {name: ", ".join(r["why"] for r in results if r["case"] == name and r["why"]) for name in names}


def refused(path: Path) -> tuple[Measured, dict[str, Any], list[str]]:
    """The numbers of a hosted run, and every reason against a GPU for this model."""
    one = measured(path, hosted=True)
    numbers = {**one.numbers, **live_numbers(path)}
    why = [f"{g.name}: {show(numbers.get(g.number), g.unit)}, {g.text}" for g in GATES if not g.kept(numbers)]
    if not one.setup.get("hosted"):
        why = ["these results do not come from a hosted service"]
    elif one.end != "done":
        why = [f"not measured to the end: {one.end}", *why]
    elif old := _changed(one.setup):
        why = [f"the test has changed since: {', '.join(old)}", *why]
    elif one.setup["plan"] != Plan().described():
        why = ["it was played with other cases", *why]
    elif missing := len(Plan().wanted() - read(path)[1].keys()):
        why = [f"{missing} of {len(Plan().wanted())} plays are missing", *why]
    return one, numbers, why


def _changed(old: Mapping[str, Any]) -> list[str]:
    now = {**common(1), "test_hash": test_hash()}
    return [key for key in ("test_hash", "prompt_hash", "cases_hash") if old.get(key) != now[key]]


def why_not(model: str, files: Sequence[Path]) -> list[str]:
    """Why a model may not have a GPU. Empty when one of the results is good enough."""
    reasons = [refused(path)[2] for path in files if read(path)[0].get("model", "").lower() == model.lower()]
    if not reasons:
        return ["it was not measured with a hosted service"]
    return min(reasons, key=len)


def precisions(model: str, files: Sequence[Path]) -> set[str]:
    """In which precisions the results for a model were made."""
    setups = [read(path)[0] for path in files]
    return {s["precision"].lower() for s in setups if s.get("model", "").lower() == model.lower()}


def forbidden(models: Sequence[str], files: Sequence[Path]) -> list[str]:
    """One line for every model that may not have a GPU."""
    found = {model: why_not(model, files) for model in models}
    return [f"{model} may not have a GPU yet: {'; '.join(why)}" for model, why in found.items() if why]


def report(files: Sequence[Path]) -> str:
    """Markdown for the hosted runs, and for the feed on a GPU."""
    out = []
    for path in files:
        setup, found = read(path)
        out.append(_hosted(path) if setup.get("hosted") else _feed(setup["name"], found))
    return "\n".join(out)


def _hosted(path: Path) -> str:
    one, numbers, why = refused(path)
    s = one.setup
    where = f"{s['provider']}, {s['precision']}, thinking: {s['thinking']}, {numbers['cases']} cases"
    rows = [f"| {g.name} | {show(numbers.get(g.number), g.unit)} | {g.text} |" for g in GATES]
    by_pictures = [
        f"| Live screen, {n} picture{'s' if n > 1 else ''} at a time | {show(share, '%')} | |"
        for n, share in numbers["live_by_pictures"].items()
    ]
    lost = [
        f"- Live, {n} at a time, {name}: {reasons}"
        for n, cases in numbers["live_lost"].items()
        for name, reasons in cases.items()
    ]
    end = (
        ["**No GPU for this model.**", *(f"- {reason}" for reason in why)]
        if why
        else ["**It may have a GPU.**"]
    )
    return "\n".join(
        [
            f"## {one.name}", "", f"{where}. Its times mean nothing.", "",
            "| | Measured | Limit |", "|---|---|---|", *rows, *by_pictures,
            f"| Controls that it hit | {show(numbers['hits'], '%')} | |",
            f"| Lines not in the format | {show(numbers['bad_lines'], '%')} | |", "",
            *end, *(["", "What went wrong with a live screen:", *lost] if lost else []), "",
        ]
    )  # fmt: skip


def _feed(name: str, found: Mapping[tuple[str, str], Any]) -> str:
    rows = []
    for (kind, key), level in found.items():
        if kind != "level" or not level.get("rate"):
            continue
        times = [*level["first_step_ms"], *[float("inf")] * level["errors"]]
        p50, p95 = (show(percentile(times, share), "ms") for share in (0.5, 0.95))
        rows.append(f"| {key} | {p50} | {p95} | {level['passed_over']} | {level['questions']} |")
    if not rows:
        return f"## {name}\n\nNo live feed was measured.\n"
    head = "| Feed | First step, p50 | First step, p95 | Pictures passed over | Pictures answered |"
    return "\n".join([f"## {name}", "", head, "|---|---|---|---|---|", *rows, ""])
