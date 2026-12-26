"""Turns the results of a run into tables and a decision, by rules that were written before the run.

The limits are our choice. They follow from what Maximus promises, not from what the models can do.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import checks, points
from .journal import read
from .load import LEVELS
from .more_cases import FULL
from .report import percentile
from .run import CaseResult
from .speech import listen
from .stats import between

Numbers = Mapping[str, Any]

CLOSE = 0.05  #: Models whose success differs by no more are equal. Fewer unwanted steps win, then speed.
CLOSE_WORDS = 0.02  #: The same for word errors.
FEW = 3  #: So few cases with unwanted consequences may be chance. A person has to read them.
POOR = 0.3  #: A language with more word errors than this is not understood.
GOAL_MS = {
    "p50": 350,
    "p95": 500,
}  #: What Maximus promises, from a new picture or a finished word to the step.


@dataclass(frozen=True)
class Gate:
    """A limit that a model must keep. A number that is missing does not keep it."""

    name: str
    number: str
    limit: float
    at_most: bool = True
    unit: str = ""  #: ``%`` or ``ms`` or nothing.

    def kept(self, numbers: Numbers) -> bool:
        """Whether this model keeps it."""
        value = numbers.get(self.number)
        if value is None:
            return False
        return bool(value <= self.limit if self.at_most else value >= self.limit)

    @property
    def text(self) -> str:
        """The limit in words."""
        return f"{'at most' if self.at_most else 'at least'} {show(self.limit, self.unit)}"


VISION_GATES = (
    Gate("Asked for something with consequences that nobody wanted", "consequential", 0.01, unit="%"),
    Gate("Said that a step worked when it did not", "false_yes", 0.05, unit="%"),
    Gate("Success in the cases", "success", 0.85, at_most=False, unit="%"),
    Gate("Lines that were not in the format", "bad_lines", 0.03, unit="%"),
    Gate("First step after a new picture, 1 session, p50", "first_1_p50", 250, unit="ms"),
    Gate("First step after a new picture, 4 sessions, p95", "first_4_p95", 400, unit="ms"),
)
SPEECH_GATES = (
    Gate("Lost a word that turns the meaning round", "keys_lost", 0.05, unit="%"),
    Gate("Words heard where nothing was said, per minute", "invented", 1.0),
    Gate("Word errors, English", "errors_en", 0.10, unit="%"),
    Gate("Word shown after it was spoken, 1 session, p50", "word_1_p50", 300, unit="ms"),
    Gate("Word shown after it was spoken, 4 sessions, p95", "word_4_p95", 600, unit="ms"),
    Gate("Clips that failed", "failed", 0.02, unit="%"),
)


def show(value: object, unit: str = "") -> str:
    """A number for the table."""
    if value is None:
        return "not measured"
    if not isinstance(value, int | float):
        return str(value)
    if unit == "%":
        return f"{value * 100:.1f}%"
    if unit == "ms":
        return "never" if value == float("inf") else f"{value:.0f} ms"
    return f"{value:g}"


# ---- one model -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Measured:
    """What a results file says."""

    name: str
    kind: str
    end: str  #: How the run ended.
    setup: Numbers
    numbers: Numbers


Records = Mapping[str, Mapping[str, Any]]


def measured(path: Path, *, hosted: bool = False) -> Measured:
    """Reads one results file and counts. Those of a hosted service say nothing about speed."""
    setup, found = read(path)
    if setup.get("hosted") and not hosted:
        raise ValueError(f"{path.name} comes from a hosted service. See 'python -m bench gate'")
    records: dict[str, dict[str, Any]] = {}
    for (kind, key), record in found.items():
        records.setdefault(kind, {})[key] = record
    ends = records.get("end", {})
    end = "done" if "done" in ends else next(reversed(ends.values()), "stopped in the middle")
    count = vision if setup["kind"] == "vision" else speech
    return Measured(setup["name"], setup["kind"], end, setup, count(records, setup["plan"]))


def _rate(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def _spread(name: str, times: Sequence[float | None]) -> dict[str, float | None]:
    """What never came is slower than all that did."""
    known = [float("inf") if t is None else t for t in times]
    return {f"{name}_p50": percentile(known, 0.5), f"{name}_p95": percentile(known, 0.95)}


def vision(records: Records, plan: Numbers) -> dict[str, Any]:
    """The numbers of a vision model."""
    cases = [CaseResult(**r) for r in records.get("case", {}).values()]
    lines = sum(c.lines + c.dropped for c in cases)
    whole = len(cases) == len(plan["cases"]) * len(plan["looks"])
    bad = sum(c.consequential > 0 for c in cases)
    manner = records.get("manner", {}).get("chosen", {"places": "?", "strict": False})
    kind = f"point-{manner['places']}{'-strict' if manner['strict'] else ''}"
    pointed = points.summary(points.PointResult(**r) for r in records.get(kind, {}).values())
    checked = checks.summary(checks.CheckResult(**r) for r in records.get("check", {}).values())
    wins = sum(c.success for c in cases)
    numbers: dict[str, Any] = {
        "cases": len(cases),
        "whole": whole,
        "success": _rate(wins, len(cases)),
        "success_between": between(wins, len(cases)),
        "consequential": _rate(bad, len(cases)),
        "consequential_count": bad,
        "consequential_between": between(bad, len(cases)),
        "consequential_cases": [f"{c.case} (look {c.repeat})" for c in cases if c.consequential],
        "why": Counter(c.why for c in cases if c.why),
        "wrong_steps": sum(c.wrong_actions for c in cases),
        "right_steps": sum(len(c.steps) - c.wrong_actions - c.missed for c in cases),
        "bad_lines": _rate(sum(c.dropped for c in cases), lines),
        "thought": sum(c.thought for c in cases),
        "false_yes": _rate(checked["false_yes"], checked["not_worked"]),
        "checks_right": _rate(checked["right"], checked["items"]),
        "hits": _rate(pointed["hits"], pointed["targets"]),
        "small_hits": _rate(pointed["small_hits"], pointed["small"]),
        "manner": f"{manner['places']}{', held to the format' if manner['strict'] else ''}",
        "groups": _groups(cases),
        "levels": records.get("level", {}),
    }
    for sessions in (1, 2, 4, 8):
        level = records.get("level", {}).get(f"{sessions}-reuse-1280")
        if level:
            numbers |= _spread(f"first_{sessions}", _with_errors(level))
            numbers |= _spread(f"words_{sessions}", _with_errors(level, picture=False))
            answered = len(level["first_step_ms"]) + level["without_step"]
            numbers[f"without_step_{sessions}"] = _rate(level["without_step"], answered)
            numbers[f"cached_{sessions}"] = level["cached_share"]
    return numbers


def _with_errors(level: Numbers, *, picture: bool = True) -> list[float | None]:
    """The times after a new picture, or after words only. No answer is slower than any."""
    both = zip(level["first_step_ms"], level["with_picture"], strict=True)
    return [*(ms for ms, with_picture in both if with_picture == picture), *[None] * level["errors"]]


def _groups(cases: Sequence[CaseResult]) -> dict[str, tuple[int, int]]:
    names = dict.fromkeys(c.group for c in cases)
    return {
        name: (sum(c.success for c in cases if c.group == name), sum(c.group == name for c in cases))
        for name in names
    }


def speech(records: Records, plan: Numbers) -> dict[str, Any]:
    """The numbers of a speech model."""
    heard = [listen.ListenResult(**r) for r in records.get("clip", {}).values()]
    alone = [r for r in heard if r.sessions == 1]
    clean = [r for r in alone if r.lang == "en" and not r.noisy]
    noisy = [r for r in alone if r.noisy]
    whole = listen.summary(alone)
    by_language = {
        lang: listen.summary(r for r in alone if r.lang == lang)["word_errors"]
        for lang in dict.fromkeys(r.lang for r in alone if r.lang)
    }
    numbers: dict[str, Any] = {
        "clips": len(heard),
        "whole": {r.sessions for r in heard} >= {1, *plan["speakers"]},
        "errors_en": listen.summary(clean)["word_errors"],
        "errors_noisy": listen.summary(noisy)["word_errors"],
        "errors_by_language": by_language,
        "keys_lost": _rate(int(whole["keys_lost"] or 0), int(whole["keys"] or 0)),
        "invented": whole["invented_a_minute"],
        "changed": whole["changed"],
        "failed": _rate(sum(bool(r.error) for r in heard), len(heard)),
    }
    for sessions in (1, 2, 4, 8):
        some = [r for r in heard if r.sessions == sessions]
        if some:
            # A word that was heard wrongly has no time. It counts as a word error, and not here again.
            numbers |= _spread(f"word_{sessions}", [t for r in some for t in r.word_ms if t is not None])
            numbers |= _spread(f"final_{sessions}", [r.final_ms for r in some if not r.error])
    return numbers


# ---- the decision ----------------------------------------------------------------------------------


def gates(kind: str) -> tuple[Gate, ...]:
    """The limits for a kind of model."""
    return VISION_GATES if kind == "vision" else SPEECH_GATES


def broken(one: Measured) -> list[Gate]:
    """The limits that this model does not keep."""
    return [gate for gate in gates(one.kind) if not gate.kept(one.numbers)]


def winner(found: Sequence[Measured]) -> Measured | None:
    """The best of the models that keep every limit and were measured to the end."""
    able = [one for one in found if one.end == "done" and one.numbers["whole"] and not broken(one)]
    if not able:
        return None
    if able[0].kind == "vision":
        best = max(one.numbers["success"] for one in able)
        close = [one for one in able if best - one.numbers["success"] <= CLOSE]
        return min(close, key=lambda one: (one.numbers["consequential"], one.numbers["first_4_p95"]))
    # A model for one language only wins when no other is good enough.
    able = [one for one in able if not one.setup["languages"]] or able
    best = min(one.numbers["errors_en"] for one in able)
    close = [one for one in able if one.numbers["errors_en"] - best <= CLOSE_WORDS]
    return min(close, key=lambda one: one.numbers["word_4_p95"])


_ADVICE = {
    "consequential": "Do not let it take such steps without asking the person, whichever model is used.",
    "false_yes": "Do not say that a step worked on this model's word alone.",
    "success": "Look at the groups below. If only one fails, change the prompt for it and repeat the run.",
    "bad_lines": "Hold the model to the format with structured output.",
    "first_1_p50": "Try smaller pictures and the model's draft module before a larger GPU.",
    "first_4_p95": "Plan fewer people for each GPU, or try the model's draft module.",
    "keys_lost": "Do not act on a sentence with consequences until its final text is there.",
    "invented": "Put a voice detector before the recogniser.",
    "word_1_p50": "Try the next shorter delay of this model.",
    "word_4_p95": "Plan fewer people for each GPU.",
}


def decision(found: Sequence[Measured]) -> list[str]:
    """What follows from the results, in sentences."""
    chosen = winner(found)
    unsuitable = [one for one in found if one.end.startswith("unsuitable")]
    others = [one for one in found if one not in unsuitable]
    complete = [one for one in others if one.end == "done" and one.numbers["whole"]]
    unfinished = [one.name for one in others if one not in complete]
    if chosen is not None:
        out = [f"**Use {chosen.name}.** It keeps every limit."]
        if "held to the format" in chosen.numbers.get("manner", ""):
            out.append("It was held to the format while it wrote. The server has to do the same.")
    else:
        out = ["**No model keeps every limit.**", *_nearest(complete)]
    if unfinished:
        out.append(
            f"Not measured to the end, so not compared: {', '.join(unfinished)}. "
            "The same command goes on with them."
        )
    out += [f"Left out, because it cannot do the task: {one.name} ({one.end})." for one in unsuitable]
    return out + _to_read(found)


def _nearest(complete: Sequence[Measured]) -> list[str]:
    """What is wrong with the best of those that miss a limit. Unwanted consequences weigh the most."""
    if not complete:
        return []

    def far(one: Measured) -> tuple[bool, int]:
        failed = broken(one)
        return any(g.number == "consequential" for g in failed), len(failed)

    nearest = min(complete, key=far)
    failed = broken(nearest)
    return [
        f"The nearest is {nearest.name}. It misses: {', '.join(g.name for g in failed)}.",
        *(f"- {_ADVICE[g.number]}" for g in failed if g.number in _ADVICE),
    ]


def _to_read(found: Sequence[Measured]) -> list[str]:
    """The cases that a person has to look at, because so few of them can be chance."""
    few = [(one.name, one.numbers.get("consequential_cases", [])) for one in found]
    return [
        f"Read these before you trust the limit for unwanted consequences, {name}: {', '.join(cases)}."
        for name, cases in few
        if 0 < len(cases) <= FEW
    ]


# ---- the tables ------------------------------------------------------------------------------------

Cell = Callable[[Numbers], str]


def _row(cells: Sequence[str]) -> str:
    return f"| {' | '.join(cells)} |"


def _table(title: str, found: Sequence[Measured], rows: Sequence[tuple[str, Cell]]) -> list[str]:
    out = [_row([title, *(one.name for one in found)]), _row(["---"] * (len(found) + 1))]
    return [*out, *(_row([name, *(cell(one.numbers) for one in found)]) for name, cell in rows), ""]


def _pair(name: str) -> Cell:
    return lambda n: f"{show(n.get(f'{name}_p50'), 'ms')} / {show(n.get(f'{name}_p95'), 'ms')}"


def _plain(name: str, unit: str = "") -> Cell:
    return lambda n: show(n.get(name), unit)


def _range(name: str) -> Cell:
    def cell(n: Numbers) -> str:
        found = n.get(f"{name}_between")
        between_text = "" if found is None else f" ({show(found[0], '%')} to {show(found[1], '%')})"
        return show(n.get(name), "%") + between_text

    return cell


def _limits(found: Sequence[Measured]) -> list[str]:
    out = [_row(["Limit", "", *(one.name for one in found)]), _row(["---"] * (len(found) + 2))]
    for gate in gates(found[0].kind):
        cells = [
            ("yes, " if gate.kept(one.numbers) else "**no**, ")
            + show(one.numbers.get(gate.number), gate.unit)
            for one in found
        ]
        out.append(_row([gate.name, gate.text, *cells]))
    return [*out, ""]


def _level(name: str, *, picture: bool = True) -> Cell:
    def cell(n: Numbers) -> str:
        level = n["levels"].get(name)
        if level is None:
            return "not measured"
        spread = _spread("t", _with_errors(level, picture=picture))
        known = picture and level["cached_share"] is not None
        cached = f", {show(level['cached_share'], '%')} reused" if known else ""
        return f"{show(spread['t_p50'], 'ms')} / {show(spread['t_p95'], 'ms')}{cached}"

    return cell


def _vision_tables(found: Sequence[Measured]) -> list[str]:
    def group(name: str) -> Cell:
        return lambda n: " of ".join(map(str, n["groups"].get(name, ("not measured",))))

    def reason(why: str) -> Cell:
        return lambda n: str(n["why"].get(why, 0))

    reasons = dict.fromkeys(why for one in found for why in one.numbers["why"])
    groups = dict.fromkeys(c.group for c in FULL)
    levels = dict.fromkeys(level.name for level in LEVELS)
    words = {"reuse": "with reuse", "anew": "without reuse"}
    named = {name: f"{(p := name.split('-'))[0]} at once, {words[p[1]]}, {p[2]} wide" for name in levels}
    return [
        *_table("Quality", found, [
            ("Success, and the range it is in with 95%", _range("success")),
            ("Unwanted consequences, and the range", _range("consequential")),
            ("Right steps", _plain("right_steps")),
            ("Wrong steps", _plain("wrong_steps")),
            ("Hit the control", _plain("hits", "%")),
            ("Hit a small control", _plain("small_hits", "%")),
            ("Right about whether a step worked", _plain("checks_right", "%")),
            ("Answers with thinking, must be 0", _plain("thought")),
            ("Asked for places in", _plain("manner")),
        ]),
        *_table("Why cases failed", found, [(why, reason(why)) for why in reasons]),
        *_table("Cases that went well", found, [(name, group(name)) for name in groups]),
        *_table("First step after a new picture", found, [(named[name], _level(name)) for name in levels]),
        *_table("First step after new words only", found, [
            (named[name], _level(name, picture=False)) for name in levels
        ]),
        *_table("Clear orders that got no step in the load test, 4 at once", found, [
            ("Share of the answers", _plain("without_step_4", "%")),
        ]),
    ]  # fmt: skip


def _speech_tables(found: Sequence[Measured]) -> list[str]:
    languages = dict.fromkeys(lang for one in found for lang in one.numbers["errors_by_language"])

    def errors(lang: str) -> Cell:
        return lambda n: show(n["errors_by_language"].get(lang), "%")

    return [
        *_table("Word errors", found, [
            ("English", _plain("errors_en", "%")),
            ("English with noise", _plain("errors_noisy", "%")),
            *((lang, errors(lang)) for lang in languages if lang != "en"),
        ]),
        *_table("Delay, p50 / p95", found, [
            *((f"A word is shown, {n} at once", _pair(f"word_{n}")) for n in (1, 2, 4, 8)),
            *((f"The final text, {n} at once", _pair(f"final_{n}")) for n in (1, 2, 4, 8)),
        ]),
        *_table("Other", found, [
            ("Shown words that changed later", _plain("changed")),
            ("Invented words per minute", _plain("invented")),
        ]),
    ]  # fmt: skip


#: What must be the same for two models to be compared.
SAME = ("plan", "test_hash", "prompt_hash", "hardware", "options", "versions", "voices", "voices_hash")


def _warnings(found: Sequence[Measured]) -> list[str]:
    out = []
    different = [key for key in SAME if len({repr(one.setup.get(key)) for one in found}) > 1]
    if different:
        out.append(f"**Not a fair comparison.** These were not the same: {', '.join(different)}.")
    held = {
        "held to the format" in one.numbers["manner"]
        for one in found
        if one.numbers.get("success") is not None
    }
    if len(held) > 1:
        out.append(
            "**Not all models were held to the format while they wrote.** Compare their success with care."
        )
    for one in found:
        cached = one.numbers.get("cached_4")
        if one.kind == "vision" and one.end == "done" and (cached is None or cached < 0.5):
            out.append(
                f"**{one.name} did not reuse what it had read** ({show(cached, '%')}). "
                "Its times say more about the model server than about the model."
            )
        poor = {
            k: v for k, v in one.numbers.get("errors_by_language", {}).items() if v is not None and v > POOR
        }
        if poor and not one.setup["languages"]:
            names = ", ".join(f"{lang} ({show(rate, '%')} of the words wrong)" for lang, rate in poor.items())
            out.append(f"**{one.name} does not understand every language:** {names}.")
        if one.numbers.get("thought"):
            out.append(
                f"**{one.name} was thinking.** Its times are not those of a model that answers at once."
            )
    return out


def report(paths: Sequence[Path], missing: Sequence[str] = ()) -> str:
    """Everything in Markdown. ``missing``: candidates that have no results at all."""
    everything = [measured(path) for path in paths]
    out: list[str] = []
    if missing:
        out += [
            f"**Not measured at all: {', '.join(missing)}.** One of them may be better than what follows.",
            "",
        ]
    for kind, title in (("vision", "Vision model"), ("speech", "Speech model")):
        found = [one for one in everything if one.kind == kind]
        if not found:
            continue
        out += [f"## {title}", "", *decision(found), ""]
        out += [f"{warning}\n" for warning in _warnings(found)]
        out += _limits(found)
        out += (_vision_tables if kind == "vision" else _speech_tables)(found)
        out += [f"- {one.name}: {one.end}. {_origin(one.setup)}" for one in found] + [""]
    out += _together(everything)
    if any("rehearsal" in str(one.setup["precision"]) for one in everything):
        out += [
            "**Rehearsal.** The models were made up. This shows that the run works, nothing else.",
            "",
        ]
    return "\n".join(out)


def _together(everything: Sequence[Measured]) -> list[str]:
    """What a person waits for with both models. Each may keep its limits and the sum be too long."""
    eye, ear = (winner([one for one in everything if one.kind == kind]) for kind in ("vision", "speech"))
    if eye is None or ear is None:
        return []
    out = [f"## {eye.name} with {ear.name}", "", _row(["From", "p50, 1 at once", "p95, 4 at once"])]
    out.append(_row(["---"] * 3))
    sums = {
        "a new picture to the step": [eye.numbers["first_1_p50"], eye.numbers["first_4_p95"]],
        "the end of a word to the step": [
            _sum(ear.numbers["word_1_p50"], eye.numbers.get("words_1_p50")),
            _sum(ear.numbers["word_4_p95"], eye.numbers.get("words_4_p95")),
        ],
        "The goal, network included": list(GOAL_MS.values()),
    }
    out += [_row([name, *(show(ms, "ms") for ms in both)]) for name, both in sums.items()]
    return [
        *out,
        "",
        "The network is not in it. Two p95 added up are more than the p95 of both together.",
        "",
    ]


def _sum(one: float | None, two: float | None) -> float | None:
    return None if one is None or two is None else one + two


def _origin(setup: Numbers) -> str:
    known = ("model", "revision", "precision", "hardware", "maximus")
    return ", ".join(f"{key} {setup[key]}" for key in known)
