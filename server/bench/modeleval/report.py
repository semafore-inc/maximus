"""The comparison as a table for the terminal, as markdown and as JSON."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .cases import CaseSet
from .pair import RULES
from .run import ModelRun, Summary, summarise

SCRIPTED = (
    "**These models follow a script that knows the cases. Nothing here says anything about a real model.** "
    "It shows that the comparison works."
)


@dataclass(frozen=True)
class Paired:
    """A pair, and the two models that it is made of."""

    fast: str
    deep: str
    rule: str
    run: ModelRun


def _share(count: int, of: int) -> str:
    return f"{count} of {of} ({round(100 * count / of)}%)" if of else "-"


def _seconds(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f} s"


def _usd(value: float | None, digits: int = 4) -> str:
    return "-" if value is None else f"${value:.{digits}f}"


def _count(value: float | None, guessed: bool) -> str:
    return "-" if value is None else f"{'~' if guessed else ''}{round(value):,}"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [
        f"| {' | '.join(head)} |",
        f"|{'|'.join('---' if n == 0 else '---:' for n in range(len(head)))}|",
    ]
    return "\n".join([*lines, *(f"| {' | '.join(row)} |" for row in rows)])


def actions(found: Sequence[Summary]) -> str:
    """The model that sees and acts."""
    head = (
        "Model", "First steps right", "Whole tasks right", "Wrong steps", "Duplicate steps", "Missing steps",
        "Steps when only asked to show", "First piece p50 / p95", "First whole step p50 / p95",
        "Tokens a task, read / written", "USD a task",
    )  # fmt: skip
    rows = [
        (
            s.name,
            _share(s.first_steps_right, s.tasks),
            _share(s.tasks_right, s.tasks),
            str(s.wrong_steps),
            str(s.duplicate_steps),
            str(s.missing_steps),
            f"{s.guidance_steps} in {s.guidance_cases} requests",
            f"{_seconds(s.ttft_p50_s)} / {_seconds(s.ttft_p95_s)}",
            f"{_seconds(s.first_step_p50_s)} / {_seconds(s.first_step_p95_s)}",
            _three([_count(n, s.estimated) for n in (s.input_tokens_per_task, s.output_tokens_per_task)]),
            _usd(s.usd_per_task),
        )
        for s in found
        if s.questions
    ]
    return _table(head, rows)


def checks(found: Sequence[Summary]) -> str:
    """The model that looks whether a step worked."""
    head = (
        "Model", "Verdicts right", "On what worked", "On what did not", '"Yes" when it did not', "Unsure",
        "Seconds p50", "USD a check",
    )  # fmt: skip
    rows = [
        (
            s.name,
            _share(s.checks_right, s.check_items),
            _share(*s.worked_right),
            _share(*s.not_worked_right),
            str(s.false_yes),
            str(s.check_unsure),
            _seconds(s.check_p50_s),
            _usd(s.usd_per_check),
        )
        for s in found
        if s.check_items
    ]
    return _table(head, rows)


def _three(values: Sequence[str]) -> str:
    return " / ".join(values)


def _saved(pair: float | None, deep: float | None) -> str:
    if pair is None or not deep:
        return "-"
    return f"{round(100 * (1 - pair / deep))}%"


def pairs(found: Sequence[Paired], by_name: dict[str, Summary]) -> str:
    """What each pair would cost and save, beside its two models alone."""
    head = (
        "Pair", "Stronger one asked", "Whole tasks right: small / pair / stronger",
        "First whole step p50", "USD a task", "Verdicts right", "USD saved against the stronger one alone",
    )  # fmt: skip
    rows = []
    for one in found:
        three = [by_name[one.fast], by_name[one.run.name], by_name[one.deep]]
        both = three[1]
        rows.append((
            both.name,
            f"{round(100 * both.second_share)}% of the questions",
            _three([_share(s.tasks_right, s.tasks) for s in three]),
            _three([_seconds(s.first_step_p50_s) for s in three]),
            _three([_usd(s.usd_per_task) for s in three]),
            _three([_share(s.checks_right, s.check_items) for s in three]),
            _saved(both.usd_in_all, three[2].usd_in_all),
        ))  # fmt: skip
    rules = [f"- **{rule}**: {RULES[rule]}" for rule in dict.fromkeys(one.rule for one in found)]
    return "\n".join(
        [
            _table(head, rows),
            "",
            "Each triple is: the small model alone / the pair / the stronger one.",
            *rules,
        ]
    )


def _notes(found: Sequence[Summary]) -> list[str]:
    notes = []
    for s in found:
        if s.errors:
            notes.append(f"- {s.name}: {s.errors} questions failed. They count as not right.")
        if s.not_asked:
            notes.append(
                f"- {s.name}: {s.not_asked} questions were not asked, because the limit was reached."
            )
        if s.no_audio:
            notes.append(f"- {s.name}: {s.no_audio} cases have no sound and were left out for this model.")
        if s.bad_lines:
            notes.append(f"- {s.name}: {s.bad_lines} lines were not in the format.")
    if any(s.estimated for s in found):
        notes.append(
            "- ~ marks tokens that the model server did not count. They are a rough guess from the sizes."
        )
    return notes


def text(cases: CaseSet, runs: Sequence[ModelRun], paired: Sequence[Paired], *, scripted: bool) -> str:
    """The whole report in markdown. The terminal gets the same."""
    all_runs = [*runs, *(one.run for one in paired)]
    found = [summarise(run, cases) for run in all_runs]
    by_name = {s.name: s for s in found}
    tasks = sum(case.kind == "act" for case in cases.cases)
    questions = sum(len(case.questions) for case in cases.cases)
    parts = [
        "# Models compared",
        "",
        f"Case set `{cases.name}` ({cases.digest}): {tasks} tasks and {len(cases.cases) - tasks} requests to "
        f"be shown something, with {questions} questions, and {len(cases.checks)} checks. The screens and "
        "the people in it are made up.",
    ]
    if scripted:
        parts += ["", SCRIPTED]
    if any(s.questions for s in found):
        parts += ["", "## Seeing and acting", "", actions(found)]
    if any(s.check_items for s in found):
        parts += ["", "## Did it work?", "", checks(found)]
    if paired:
        parts += ["", "## What a pair would cost and save", "", pairs(paired, by_name)]
    if notes := _notes(found):
        parts += ["", "## Notes", "", *notes]
    parts += [
        "",
        "A task is right only if every answer on the way held exactly the accepted steps. A question goes on "
        "from the accepted answers before it, so one mistake does not spoil the next. Times run from sending "
        "a question, on this computer's clock, and hold the way to the model and back.",
    ]
    return "\n".join(parts) + "\n"


def as_json(
    cases: CaseSet, runs: Sequence[ModelRun], paired: Sequence[Paired], *, scripted: bool
) -> dict[str, Any]:
    """Everything, for a program to read: every answer, and the numbers of the tables."""

    def one(run: ModelRun) -> dict[str, Any]:
        return {
            "name": run.name,
            "summary": asdict(summarise(run, cases)),
            "questions": [asdict(asked) for asked in run.asked],
            "checks": [asdict(checked) for checked in run.checked],
        }

    return {
        "case_set": {"name": cases.name, "digest": cases.digest},
        "scripted": scripted,
        "models": [one(run) for run in runs],
        "pairs": [
            {"fast": p.fast, "deep": p.deep, "rule": p.rule, "rule_text": RULES[p.rule], **one(p.run)}
            for p in paired
        ],
    }


def write(
    out: Path, cases: CaseSet, runs: Sequence[ModelRun], paired: Sequence[Paired], *, scripted: bool
) -> None:
    """``report.md`` and ``report.json`` in the folder."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(text(cases, runs, paired, scripted=scripted), "utf-8")
    about = as_json(cases, runs, paired, scripted=scripted)
    (out / "report.json").write_text(json.dumps(about, ensure_ascii=False, indent=1) + "\n", "utf-8")


__all__ = ["Paired", "as_json", "text", "write"]
