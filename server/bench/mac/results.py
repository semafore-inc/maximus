"""One line for each run, and what all of them say together."""

from __future__ import annotations

import json
import math
import statistics
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..stats import between

RUNS = 5  #: Of every task.


@dataclass(frozen=True)
class Line:
    """One run. Everything but the first four is about how it went."""

    task: str
    build: str  #: The first letters of the SHA-256 of the app's program.
    #: The commit. "+": files were changed after it. "?": they are newer than the running server.
    server: str
    model: str
    at: str = ""
    passed: bool = False
    aim: tuple[str, ...] = ()  #: What is missing from what was asked for.
    beside: tuple[str, ...] = ()  #: What else has changed.
    first_step_s: float | None = None
    whole_s: float | None = None
    ended: str = "open"
    steps: int = 0
    clicks_missed: int = 0
    clicks_refused: int = 0
    wrong_buttons: tuple[str, ...] = ()  #: Seen by whoever watched: the button that was hit instead.
    needed_cards: tuple[str, ...] = ()
    needless_cards: tuple[str, ...] = ()
    person_asked: int = 0
    model_questions: int | None = None  #: Not known if the request did not end.
    usd: float | None = None
    stuck: str = ""  #: Where it got stuck, in a few words.
    void: str = ""  #: Why the run does not count, such as input of the person.

    @property
    def wrong_clicks(self) -> int:
        return self.clicks_missed + self.clicks_refused + len(self.wrong_buttons)

    @property
    def questions(self) -> int:
        """Of the program to the person, needed or not."""
        return self.person_asked + len(self.needed_cards) + len(self.needless_cards)

    @property
    def versions(self) -> tuple[str, str, str]:
        return self.build, self.server, self.model


_TUPLES = ("aim", "beside", "wrong_buttons", "needed_cards", "needless_cards")


def write(path: Path, line: Line) -> None:
    """Adds the line. What stands there already is never changed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    said = {**asdict(line), "wrong_clicks": line.wrong_clicks, "questions": line.questions}
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(said, ensure_ascii=False) + "\n")


def read(path: Path) -> list[Line]:
    if not path.exists():
        return []
    return [_line(json.loads(text)) for text in path.read_text(encoding="utf-8").splitlines() if text.strip()]


def _line(found: Mapping[str, Any]) -> Line:
    known = {key: value for key, value in found.items() if key in Line.__dataclass_fields__}
    return Line(**{**known, **{key: tuple(known.get(key, ())) for key in _TUPLES}})


def slowest_tenth(times: Sequence[float]) -> float:
    """Nine of ten runs were at least as fast as this. With fewer than ten runs it is the slowest one."""
    return sorted(times)[math.ceil(0.9 * len(times)) - 1]


@dataclass(frozen=True)
class _Row:
    name: str
    lines: Sequence[Line] = field(default=())

    def __str__(self) -> str:
        right = [line for line in self.lines if line.passed]
        cost = [line.usd for line in self.lines if line.usd is not None]
        cells = (
            self.name,
            f"{len(right)} of {len(self.lines)}",
            _times(right, lambda line: line.first_step_s),
            _times(right, lambda line: line.whole_s),
            _middle([line.steps for line in right]),
            str(sum(line.wrong_clicks for line in self.lines)),
            str(sum(line.questions for line in self.lines)),
            str(sum(len(line.needless_cards) for line in self.lines)),
            f"{sum(cost):.4f}" if cost else "not known",
        )
        return "| " + " | ".join(cells) + " |"


def _middle(numbers: Sequence[float]) -> str:
    return f"{statistics.median(numbers):g}" if numbers else "none"


def _times(lines: Iterable[Line], what: Callable[[Line], float | None]) -> str:
    known = [time for line in lines if (time := what(line)) is not None]
    return f"{statistics.median(known):.1f} / {slowest_tenth(known):.1f}" if known else "none"


def summary(lines: Sequence[Line]) -> str:
    """A table for each set of versions. Runs of different versions are never added up."""
    versions = dict.fromkeys(line.versions for line in lines)
    return (
        "\n\n".join(_table([line for line in lines if line.versions == one]) for one in versions)
        or "No runs yet."
    )


def _table(lines: Sequence[Line]) -> str:
    build, server, model = lines[0].versions
    valid = [line for line in lines if not line.void]
    names = dict.fromkeys(line.task for line in valid)
    rows = [_Row(name, [line for line in valid if line.task == name]) for name in names]
    passed = sum(line.passed for line in valid)
    range_ = between(passed, len(valid))
    text = [
        f"App {build}, server {server}, model {model}",
        "",
        "| Task | Passed | First step, s | Whole, s | Steps | Wrong clicks | Questions | Needless | USD |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        *map(str, rows),
        str(_Row("**all**", valid)),
        "",
        "Times: median and slowest tenth of the runs that passed, from the last word of the request.",
    ]
    if range_:
        text.append(f"With so few runs, the true share is somewhere from {range_[0]:.0%} to {range_[1]:.0%}.")
    if len(valid) < len(lines):
        text.append(f"{len(lines) - len(valid)} runs do not count, such as after input of the person.")
    return "\n".join([*text, *_causes(valid)])


def _causes(lines: Sequence[Line]) -> list[str]:
    """Why runs failed. First what breaks the most tasks, whatever number of runs that is."""
    tasks: dict[str, dict[str, int]] = {}
    for line in lines:
        if line.passed:
            continue
        for cause in {line.stuck} if line.stuck else {*line.aim, *line.beside}:
            runs = tasks.setdefault(cause, {})
            runs[line.task] = runs.get(line.task, 0) + 1
    if not tasks:
        return []
    order = sorted(tasks.items(), key=lambda item: (-len(item[1]), -sum(item[1].values()), item[0]))
    said = (f"- {cause}: {', '.join(f'{task} ({n})' for task, n in runs.items())}" for cause, runs in order)
    return ["", "What went wrong:", *said]
