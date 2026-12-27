"""Turns tries into the middle, the slow end, and how sure both are."""

from __future__ import annotations

import math
import random
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from maximus_server.waits import CAUSES, Spread, Summary, Waited, summary

from ..report import percentile
from ..stats import between
from .play import Try


@dataclass(frozen=True)
class Moment:
    """Many times of one kind, in milliseconds. ``_from`` and ``_to`` hold the true value 95 times of 100."""

    n: int
    p50: float | None = None
    p95: float | None = None
    never: int = 0
    p50_from: float | None = None
    p50_to: float | None = None
    p95_from: float | None = None
    p95_to: float | None = None  #: ``None``: too few tries to say. It takes 72.


def moment(times: Iterable[float | None]) -> Moment:
    """What never happened was slower than everything that did."""
    ordered = sorted(math.inf if t is None else t for t in times)
    if not ordered:
        return Moment(0)
    low, high = _range(ordered, 0.5)
    slow_low, slow_high = _range(ordered, 0.95)
    return Moment(
        len(ordered),
        _known(percentile(ordered, 0.5)),
        _known(percentile(ordered, 0.95)),
        ordered.count(math.inf),
        _known(low),
        _known(high),
        _known(slow_low),
        _known(slow_high),
    )


def _known(value: float | None) -> float | None:
    return None if value is None or math.isinf(value) else value


def _range(ordered: Sequence[float], share: float) -> tuple[float | None, float | None]:
    """The two values between which the true percentile lies, whatever the times are like (binomial)."""
    n = len(ordered)
    below, low, high = 0.0, None, None
    for k in range(n):  # the chance that at most ``k`` of the times are below the true percentile
        below += _chance(n, k, share)
        if below <= 0.025:
            low = ordered[k]
        if high is None and below >= 0.975:
            high = ordered[k]
    return low, high


def _chance(n: int, k: int, share: float) -> float:
    ways = math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    return math.exp(ways + k * math.log(share) + (n - k) * math.log(1 - share))


@dataclass(frozen=True)
class Found:
    """All tries under the same conditions."""

    tries: int
    finished: int
    first: Moment
    after_speech: Moment
    react: Moment
    total: Moment
    stop: Moment
    after_stop: int
    unwanted: int
    early: int
    late: int
    steps: int
    questions: int
    checks: int
    dropped: int
    empty: int


def moments(tries: Sequence[Try]) -> Found:
    """Puts them together. Those that were stopped count for that alone, and for what they did wrong."""
    whole = [t for t in tries if t.request != "stopped"]
    stopped = [t for t in tries if t.request == "stopped"]
    return Found(
        tries=len(tries),
        finished=sum(t.finished for t in tries),
        first=moment(t.first_ms for t in whole),
        after_speech=moment(t.after_speech_ms for t in whole),
        react=moment(ms for t in whole for ms in t.react_ms),
        total=moment(t.total_ms for t in whole),
        stop=moment(t.stop_ms for t in stopped if t.said_stop),
        after_stop=sum(t.after_stop for t in stopped),
        unwanted=sum(t.unwanted for t in tries),
        early=sum(t.early for t in tries),
        late=sum(t.late for t in tries),
        steps=sum(t.right for t in whole),
        questions=sum(t.questions for t in whole),
        checks=sum(t.checks for t in whole),
        dropped=sum(t.dropped for t in whole),
        empty=sum(t.empty for t in whole),
    )


_TIMES = {
    "first": "Word to first step",
    "after_speech": "End of speech to first step",
    "react": "Screen to next step",
    "total": "End of speech to finished",
    "stop": "“Stop” to stopped",
}
#: What a faster server may pay with: a step that runs sooner more often runs before it is taken back.
_COUNTS = {
    "questions": "Questions",
    "unwanted": "Unwanted steps",
    "early": "Done, then taken back",
    "late": "Done though taken back",
    "after_stop": "After “stop”",
    "finished": "Finished as asked",
}


def table(groups: Mapping[str, Sequence[Try]]) -> str:
    """Markdown: the times under all conditions, and then the counts."""
    found = {name: moments(tries) for name, tries in groups.items()}
    head = "| ms, p50 / p95 | " + " | ".join(_TIMES.values()) + " |\n|---|" + "---:|" * len(_TIMES)
    lines = [
        f"| {name} | " + " | ".join(_cell(getattr(one, key)) for key in _TIMES) + " |"
        for name, one in found.items()
    ]
    return "\n".join([head, *lines, "", _counts(found)])


def _cell(one: Moment) -> str:
    if not one.n:
        return "–"
    return f"{_ms(one.p50)} / {_ms(one.p95)}"


def _ms(value: float | None) -> str:
    return "never" if value is None else f"{value:.0f}"


def _counts(found: Mapping[str, Found]) -> str:
    head = (
        "| Count | Finished as asked | Unwanted steps | Done, then taken back | Done though taken back "
        "| After “stop” | Questions a step | Without a step | Cut short | Checks |\n|---|" + "---:|" * 9
    )
    lines = [
        f"| {name} | {one.finished} of {one.tries}{_sure(one)} | {one.unwanted} | {one.early} | {one.late} "
        f"| {one.after_stop} | {one.questions / max(1, one.steps):.2f} | {one.empty} | {one.dropped} "
        f"| {one.checks} |"
        for name, one in found.items()
    ]
    return "\n".join([head, *lines])


def _sure(one: Found) -> str:
    sure = between(one.finished, one.tries)
    return f" ({sure[0]:.0%} to {sure[1]:.0%})" if sure else ""


def ranges(groups: Mapping[str, Sequence[Try]]) -> str:
    """How sure each time is."""
    lines = ["| ms, 95 % range | Moment | n | p50 | p95 |", "|---|---|---:|---:|---:|"]
    for name, tries in groups.items():
        found = moments(tries)
        for key, title in _TIMES.items():
            one: Moment = getattr(found, key)
            if one.n:
                lines.append(
                    f"| {name} | {title} | {one.n} | {_span(one.p50_from, one.p50_to)} "
                    f"| {_span(one.p95_from, one.p95_to)} |"
                )
    return "\n".join(lines)


def _span(low: float | None, high: float | None) -> str:
    return f"{'?' if low is None else f'{low:.0f}'} to {'?' if high is None else f'{high:.0f}'}"


def compared(before: Mapping[str, Sequence[Try]], after: Mapping[str, Sequence[Try]]) -> str:
    """Two servers under the same conditions, with the same draws."""
    lines = ["| before → after | " + " | ".join([*_TIMES.values(), *_COUNTS.values()]) + " |"]
    lines.append("|---|" + "---:|" * (len(_TIMES) + len(_COUNTS)))
    for name in [name for name in after if name in before]:
        old, new = moments(before[name]), moments(after[name])
        times = [f"{_cell(getattr(old, key))} → {_cell(getattr(new, key))}" for key in _TIMES]
        counts = [f"{getattr(old, key)} → {getattr(new, key)}" for key in _COUNTS]
        lines.append(f"| {name} | " + " | ".join([*times, *counts]) + " |")
    return "\n".join(lines)


#: The times that every try has once, so that two servers can be compared try by try.
_PAIRED = (_TIMES["first"], _TIMES["total"])
_AGAIN = 2000  #: How often the pairs are drawn again to find the range.


def sooner(before: Mapping[str, Sequence[Try]], after: Mapping[str, Sequence[Try]]) -> str:
    """How many ms sooner the same try went on average, and how sure that is (95 % range).

    Both servers met the same speech and the same programs in a pair. The range is about these draws alone.
    Other requests, another model or a real computer can give something else. A server that ends too early
    gains nothing here: the time until the end counts only if both finished as asked.
    """
    lines = ["| ms sooner, mean (95 % range), pairs | " + " | ".join(_PAIRED) + " |"]
    lines.append("|---|" + "---:|" * len(_PAIRED))
    for name in [name for name in after if name in before]:
        old = {(t.request, t.seed): t for t in before[name] if t.request != "stopped"}
        pairs = [(old[key], t) for t in after[name] if (key := (t.request, t.seed)) in old]
        ended = [(a, b) for a, b in pairs if a.finished and b.finished]
        cells = [
            _gain([(a.first_ms, b.first_ms) for a, b in pairs]),
            _gain([(a.total_ms, b.total_ms) for a, b in ended]),
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _gain(pairs: Sequence[tuple[float | None, float | None]]) -> str:
    gains = [a - b for a, b in pairs if a is not None and b is not None]
    if not gains:
        return "–"
    rng = random.Random(1)
    means = sorted(statistics.fmean(rng.choices(gains, k=len(gains))) for _ in range(_AGAIN))
    low, high = means[round(_AGAIN * 0.025)], means[round(_AGAIN * 0.975) - 1]
    return f"{statistics.fmean(gains):.0f} ({low:.0f} to {high:.0f}), {len(gains)}"


#: The waits that the server measures itself, see :mod:`maximus_server.waits`. A real session logs the same.
_WAITS = {
    "first_sent": "Last word to first step sent",
    "first_done": "Last word to first step done",
    "later": "Picture to next step sent",
    "after_done": "Step done to next step sent",
    "total": "Last word to finished",
}


def server_side(tries: Sequence[Try]) -> Summary:
    """What the server measured over these tries, without those that were stopped."""
    return summary([Waited.of(one) for t in tries if t.request != "stopped" for one in t.waited])


def waited(groups: Mapping[str, Sequence[Try]]) -> str:
    """Markdown: the waits on the server's own clock, and what each of them went into."""
    found = {name: server_side(tries) for name, tries in groups.items()}
    head = (
        "| server's clock, ms, p50 / p95 | "
        + " | ".join(_WAITS.values())
        + " |\n|---|"
        + "---:|" * len(_WAITS)
    )
    lines = [
        f"| {name} | " + " | ".join(_wait(getattr(one, key)) for key in _WAITS) + " |"
        for name, one in found.items()
    ]
    causes = "| Where the time went, mean ms of one wait | n | " + " | ".join(CAUSES) + " | most |"
    parts = [
        f"| {name}, {title[0].lower()}{title[1:]} | {spread.n} | "
        + " | ".join(f"{spread.causes.get(cause, 0.0) / spread.n:.0f}" for cause in CAUSES)
        + f" | {spread.most} |"
        for name, one in found.items()
        for key, title in _WAITS.items()
        if (spread := getattr(one, key)).n
    ]
    return "\n".join([head, *lines, "", causes, "|---|" + "---:|" * (len(CAUSES) + 1) + "---|", *parts])


def _wait(spread: Spread) -> str:
    return f"{_ms(spread.p50)} / {_ms(spread.p95)}" if spread.n else "–"
