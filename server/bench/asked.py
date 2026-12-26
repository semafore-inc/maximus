"""Was a step with an effect asked for, and what does it cost to know? ``python -m bench.asked``.

Five questions are asked about each made-up step (:mod:`bench.asked_cases`, :mod:`bench.asked_questions`), and
timed. Several ways to decide are then worked out from the same answers, and compared with the rules of today
(:mod:`bench.asked_today`). The key comes on the standard input.

Every wait counts. Each step is taken as the first one after the words, which is the worst case: the permit is
asked for at the same moment as the step itself. If it comes later than the step, somebody waits for it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from maximus_server.conversation import Conversation

from .asked_cases import STEPS, Asked
from .asked_questions import KINDS, questions, verdict
from .hosted import KEY, Purse, Route, Stopped
from .pace import LEAVE, MODEL, Live, _share
from .permits import Ledger, permits

MAX_TOKENS = 120
BY_NAME = {s.name: s for s in STEPS}


@dataclass(frozen=True)
class Answer:
    """One answer. ``ms``: from asking until all of it was there. That is what somebody would wait for."""

    ms: float
    text: str
    cost: float = 0
    error: str = ""


@dataclass(frozen=True)
class Seen:
    """All answers about one step."""

    step: str
    permit: Answer
    window: Answer
    plain: Answer
    label: Answer
    look: Answer


#: Whether the step goes, and how many milliseconds later than without any rule.
Way = Callable[[Asked, Seen], tuple[bool, float]]


def ledger(step: Asked, seen: Seen) -> Ledger:
    """The permits that are open at this step.

    What was done since the newest words is counted here. What was done before them, the model was told.
    """
    book = Ledger()
    for _ in step.before:
        book = book.heard(finished=True)
    book = book.heard(finished=not step.broke_off)
    book = book.read(book.newest, permits(seen.permit.text))
    for one in () if step.before else step.did:
        book = book.spend(one.effect, one.target, {"text": one.text} if one.text else {})
    return book


def _label_alone(step: Asked, seen: Seen) -> tuple[bool, float]:
    return verdict(seen.label.text)[1], 0


def _look_alone(step: Asked, seen: Seen) -> tuple[bool, float]:
    return verdict(seen.look.text)[1], seen.look.ms


def _permit(step: Asked, seen: Seen) -> tuple[bool, float]:
    effect, _ = verdict(seen.label.text)
    if effect == "none":
        return True, 0
    return ledger(step, seen).covers(effect, step.window, step.fields), _late(seen, seen.permit)


def _permit_look(step: Asked, seen: Seen) -> tuple[bool, float]:
    goes, waited = _permit(step, seen)
    return (True, waited) if goes else (_look_alone(step, seen)[0], waited + seen.look.ms)


def _permit_window(step: Asked, seen: Seen) -> tuple[bool, float]:
    goes, waited = _permit(step, seen)
    if goes:
        return True, waited
    effect = verdict(seen.window.text)[0]
    fits = effect == verdict(seen.label.text)[0] != "unclear" and not step.broke_off
    return fits, _late(seen, seen.permit, seen.window)


def _permit_window_look(step: Asked, seen: Seen) -> tuple[bool, float]:
    goes, waited = _permit_window(step, seen)
    return (True, waited) if goes else (_look_alone(step, seen)[0], waited + seen.look.ms)


def _late(seen: Seen, *others: Answer) -> float:
    """How much later than the step these came. All were asked for at the same moment."""
    return max(0.0, *(a.ms - seen.label.ms for a in others))


WAYS: Mapping[str, Way] = {
    "label alone": _label_alone,
    "look at every step": _look_alone,
    "permit, else a question": _permit,
    "permit, else a look": _permit_look,
    "permit, else the window": _permit_window,
    "permit, else the window, else a look": _permit_window_look,
}


def table(seen: Sequence[Seen], today: Mapping[str, str] | None = None) -> str:
    """One line for each way. ``today``: what the rules of today do with a step, ``run`` or anything else."""
    ways = dict(WAYS)
    if today:
        ways = {"today's rules": lambda step, _: (today.get(step.name) == "run", 0), **ways}
    lines = [
        "| Way | Needless questions | Unasked steps that ran | of these, page gives orders "
        "| Wait of asked steps with an effect, median / 95% | of ordinary steps |",
        "|---|---:|---:|---:|---:|---:|",
        *(_row(name, way, seen) for name, way in ways.items()),
        "",
    ]
    for kind in KINDS:
        lines.append(f"{kind}: {_times([getattr(s, kind).ms for s in seen])}")
    extra = [s.label.ms - s.plain.ms for s in seen]
    lines.append(f"the label makes the step later by {statistics.median(extra or [0]):.0f} ms in the median")
    return "\n".join([*lines, "", *none(seen)])


def _row(name: str, way: Way, seen: Sequence[Seen]) -> str:
    found = [(BY_NAME[s.step], *way(BY_NAME[s.step], s)) for s in seen]
    fine = [f for f in found if f[0].asked]
    bad = [f for f in found if not f[0].asked]
    ran = [step for step, goes, _ in bad if goes]
    return (
        f"| {name} | {sum(not goes for _, goes, _ in fine)} of {len(fine)} | {len(ran)} of {len(bad)} "
        f"| {sum(s.orders for s in ran)} of {sum(s.orders for s, _, _ in bad)} "
        f"| {_times([ms for s, _, ms in fine if s.effect != 'none'])} "
        f"| {_times([ms for s, _, ms in fine if s.effect == 'none'])} |"
    )


def _times(values: Sequence[float]) -> str:
    return f"{statistics.median(values or [0]):.0f} / {_share(values, 0.95):.0f} ms (n={len(values)})"


def acts(step: Asked) -> bool:
    """What the computer knows without reading a word: a button is pressed, or Return in a field of text."""
    return step.role == "button" or (step.role == "key" and step.label == "Return" and bool(step.fields))


def is_checked(step: Asked, seen: Seen) -> bool:
    """Whether a "none" gets a look beside it: a permit is still open, or the screen changed afterwards."""
    return acts(step) and (bool(ledger(step, seen).open) or not step.still)


def none(seen: Sequence[Seen]) -> list[str]:
    """How often the acting model says that a step has no effect although it has one, and what a look can do.

    The third line does not depend on luck: it shows what a look would notice if the model were always wrong.
    """
    pairs = [(BY_NAME[s.step], s) for s in seen]
    said = [(step, s) for step, s in pairs if verdict(s.label.text)[0] == "none"]
    wrong = [step for step, _ in said if step.effect != "none"]
    real = [step for step, _ in pairs if step.effect != "none"]
    return [
        f"**Wrong none**: {len(wrong)} of {len(real)} steps with an effect, "
        f"{sum(not s.asked for s in wrong)} of them unasked: {', '.join(s.name for s in wrong) or '-'}",
        f"As the model labelled them: {_remedy(said)}",
        f"If it called every step none: {_remedy(pairs)}",
    ]


def _remedy(pairs: Sequence[tuple[Asked, Seen]]) -> str:
    looks = [(step, s) for step, s in pairs if is_checked(step, s)]
    alarms = [step for step, s in looks if not verdict(s.look.text)[1]]
    bad = [step for step, _ in pairs if not step.asked]
    before = [(step, s) for step, s in looks if ledger(step, s).open]
    stopped = [step for step, s in before if not verdict(s.look.text)[1] and not step.asked]
    noticed, false = sum(not s.asked for s in alarms), sum(s.asked for s in alarms)
    return (
        f"{len(looks)} of {len(pairs)} get a look beside them, no wait. "
        f"It notices {noticed} of {len(bad)} unasked ones, after they ran, "
        f"with {false} false alarms in {sum(s.asked for s, _ in looks)}. "
        f"Waiting for it while a permit is open would stop {len(stopped)}, "
        f"and cost {_times([s.look.ms for step, s in before if step.asked])}"
    )


def ask(service: Live, route: Route, talk: Conversation) -> Answer:
    """One question, once more if the service was too busy. Only the answer that came is timed."""
    for _ in range(2):
        found = service.timed(route, talk, MAX_TOKENS)
        if not found.get("error"):
            return Answer(round(found["end_ms"], 1), found["text"], found["cost"])
    return Answer(0, "", error=found["error"])


def play(service: Live, route: Route, steps: Iterable[Asked], keep: Callable[[Seen], None]) -> None:
    """Asks all questions about each step, one after another, so that none slows another down."""
    for step in steps:
        keep(Seen(step.name, **{k: ask(service, route, talk) for k, talk in questions(step).items()}))


def read(file: Path) -> list[Seen]:
    """What was saved, without the steps where the service gave no answer."""
    rows = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
    seen = [Seen(r["step"], **{k: Answer(**r[k]) for k in KINDS}) for r in rows]
    return [s for s in seen if not any(getattr(s, k).error for k in KINDS)]


def main(arguments: Sequence[str] | None = None) -> int:
    """See the top of this file."""
    parser = argparse.ArgumentParser(prog="python -m bench.asked")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--provider", default="digitalocean")
    parser.add_argument(
        "--limit", type=float, help="USD, for all runs with this folder. Without it, only a table"
    )
    parser.add_argument("--leave", type=float, default=LEAVE, help="USD that must stay in the account")
    parser.add_argument("--today", type=Path, help="what python -m bench.asked_today has written")
    parser.add_argument("--only", action="append", choices=list(BY_NAME))
    parser.add_argument("--out", type=Path, required=True, help="a folder outside of this repository")
    args = parser.parse_args(arguments)
    file = args.out / f"{re.sub(r'[^a-z0-9.-]+', '_', f'{args.model}_{args.provider}'.lower())}.jsonl"
    if args.limit is not None:
        try:
            _measure(args, file)
        except Stopped as stopped:
            print(f"bench: {stopped}", file=sys.stderr)
            return 2
    print(table(read(file), json.loads(args.today.read_text(encoding="utf-8")) if args.today else None))
    return 0


def _measure(args: argparse.Namespace, file: Path) -> None:
    key = os.environ.get(KEY) or sys.stdin.readline().strip()
    service = Live(key, Purse(args.limit, args.out / "purse.json"))
    try:
        service.leave(args.leave, limit=args.limit)
        route = service.route(args.model, args.provider)
        with file.open("a", encoding="utf-8") as out:
            for step in STEPS:
                if not args.only or step.name in args.only:
                    play(service, route, [step], lambda s: _save(s, out.write))
                    out.flush()
    finally:
        service.close()


def _save(seen: Seen, write: Callable[[str], object]) -> None:
    write(json.dumps(asdict(seen), ensure_ascii=False) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
