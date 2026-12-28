"""Prints what a log says about its requests. Words of the person and the screen come only when asked for."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime

from .requests import Answer, Request, Step
from .where import UNEXPLAINED, where_time_went

GAPS_SHOWN = 5


def _clock(at: float) -> str:
    return datetime.fromtimestamp(at).strftime("%H:%M:%S.%f")[:-3]


def _list(counts: Mapping[str, float], sign: str = "{:.0f}") -> str:
    return ", ".join(f"{sign.format(count)} {name}" for name, count in counts.items()) or "none"


def _kinds(answers: Iterable[Answer]) -> str:
    return _list(dict(Counter(answer.kind for answer in answers).most_common()))


def _share(part: int, whole: int) -> str:
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "0"


def _cost(requests: Sequence[Request]) -> str:
    missing = sum(one.uncosted for one in requests)
    asked = sum(len(one.paid) for one in requests)
    if not asked:
        return UNKNOWN_COST
    more = f", and {missing} answers whose cost is not in the log" if missing else ""
    return f"{sum(one.cost for one in requests):.4f} USD for {asked} answers with checks and looks{more}"


UNKNOWN_COST = "unknown: the log names none"


def _steps(steps: Sequence[Step]) -> str:
    return _list(
        dict(Counter(f"{s.status}{f' ({s.reason})' if s.reason else ''}" for s in steps).most_common())
    )


def _numbers(requests: Sequence[Request]) -> list[str]:
    answers = [answer for one in requests for answer in one.answers]
    steps = [step for one in requests for step in one.steps]
    nothing: Counter[str] = Counter()
    parts: Counter[str] = Counter()
    for one in requests:
        nothing.update(one.led_to_nothing)
        parts.update(where_time_went(one).parts)
    checks = Counter(check.answer for one in requests for check in one.checks)
    return [
        f"  answers: {len(answers)}: {_kinds(answers)}; and {sum(one.looks for one in requests)} looks",
        f"  led to nothing: {_share(sum(nothing.values()), len(answers))}",
        *(f"    {count} {why}" for why, count in nothing.most_common()),
        f"  steps at the device: {len(steps)}: {_steps(steps)}",
        f"  run again: {sum(one.ran_again for one in requests)}, "
        f"written again: {sum(one.written_again for one in requests)}",
        f"  checks: {_list(dict(checks.most_common()))}",
        f"  time: {sum(parts.values()):.1f} s: {_list(dict(parts.most_common()), '{:.1f} s')}",
        f"  cost: {_cost(requests)}",
    ]


def told_request(request: Request, words: bool = False) -> str:
    """A request in short. With ``words``, also what was said and every line of the model."""
    head = f"{_clock(request.began)} request: {request.outcome}, {request.ended - request.began:.1f} s"
    gaps = sorted(where_time_went(request).gaps, key=lambda gap: -gap.seconds)[:GAPS_SHOWN]
    lines = [
        head,
        *([f"  words: {request.words}"] if words else []),
        *_numbers([request]),
        *(f"  {UNEXPLAINED}: {gap.seconds:.1f} s from {_clock(gap.at)}, after {gap.after}" for gap in gaps),
        *(f"  {_clock(note.at)} {note.what}" for note in request.notes),
        *(timeline(request) if words else []),
    ]
    return "\n".join(lines) + "\n"


def timeline(request: Request) -> list[str]:
    """Every line of the model, step and check in order. This holds what was on the screen."""
    rows = [
        (line.at, f"{answer.kind:>13} | {line.line} -> {line.fate}{f': {line.why}' if line.why else ''}")
        for answer in request.answers
        for line in answer.lines
    ]
    rows += [
        (s.ended, f"{'device':>13} | {s.id} {s.kind} {s.status} {s.reason} {s.ms_told}".rstrip())
        for s in request.steps
    ]
    rows += [
        (c.at, f"{'check':>13} | {c.id} {c.answer}, {c.after_ms:.0f} ms after it ended")
        for c in request.checks
    ]
    return [f"  {_clock(at)} {text}" for at, text in sorted(rows)]


def told_all(requests: Sequence[Request]) -> str:
    """The same numbers for a whole log."""
    if not requests:
        return "There is no request in this part of the log.\n"
    ends = _list(dict(Counter(one.outcome for one in requests).most_common()))
    return "\n".join([f"All {len(requests)} requests: {ends}", *_numbers(requests)]) + "\n"
