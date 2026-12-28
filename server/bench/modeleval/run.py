"""Asks one model every question of a set, and counts what came back."""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any, Protocol

from maximus_server.checker import Checker
from maximus_server.conversation import CHARS_PER_TOKEN, Conversation
from maximus_server.lines import LineAssembler
from maximus_server.models import ActionModel, End, ModelError, PerSession, TakesPattern

from .audio import TakesAudio, without_words
from .cases import Case, CaseSet, CheckCase, Question
from .judge import Judged, first_step, judge, read

ROLES = ("action", "check")
LIMIT = "not asked: the limit for this run is used up"


@dataclass(frozen=True)
class Price:
    """USD for a million tokens: read, read again from what the service remembers, and written."""

    input: float
    cached: float
    output: float

    def of(self, prompt: int, cached: int, output: int) -> float:
        """What one question costs."""
        return ((prompt - cached) * self.input + cached * self.cached + output * self.output) / 1e6


class Spends(Protocol):
    """Counts what a run has cost, and says when to stop."""

    @property
    def full(self) -> bool:
        """Whether nothing more may be asked."""
        ...

    def add(self, usd: float) -> None:
        """One question's cost."""
        ...


@dataclass(frozen=True)
class Asked:
    """One question to one model. Times are in seconds from sending it."""

    case: str
    index: int
    answer: str
    complete: bool
    error: str
    ttft_s: float | None  #: Until the first piece of the answer.
    first_step_s: float | None  #: Until the first whole line that is a step.
    total_s: float
    prompt_tokens: int
    cached_tokens: int
    output_tokens: int
    estimated: bool  #: The model server did not count them, so they are our rough guess.
    usd: float | None
    judged: Judged
    second: bool = False  #: In a pair: the stronger model was asked too.
    heard: bool = False  #: The model got sound in place of the words.


@dataclass(frozen=True)
class Checked:
    """One check by one model."""

    case: str
    answers: tuple[tuple[str, str], ...]
    items: int
    right: int
    unsure: int
    false_yes: int  #: Said that it worked when it did not. The person would be told "done" wrongly.
    false_no: int
    worked: tuple[int, int]  #: Right verdicts on what worked, and how many of those there are.
    not_worked: tuple[int, int]
    total_s: float
    prompt_tokens: int
    output_tokens: int
    estimated: bool
    usd: float | None
    error: str = ""
    second: bool = False


@dataclass(frozen=True)
class ModelRun:
    """Everything one model was asked."""

    name: str
    asked: tuple[Asked, ...]
    checked: tuple[Checked, ...]
    no_audio: int = 0  #: Cases left out because they have no sound and the model only hears.


# ---- measuring ---------------------------------------------------------------------------------


@dataclass
class _Call:
    began: float
    guess: int  #: Tokens of the question, roughly.
    first: float | None = None
    ended: float = 0.0
    chars: int = 0
    end: End | None = None

    @property
    def counted(self) -> bool:
        return self.end is not None and None not in (self.end.prompt_tokens, self.end.output_tokens)

    @property
    def prompt(self) -> int:
        return self.end.prompt_tokens if self.end and self.end.prompt_tokens is not None else self.guess

    @property
    def cached(self) -> int:
        return (self.end.cached_tokens if self.end else None) or 0

    @property
    def output(self) -> int:
        if self.end and self.end.output_tokens is not None:
            return self.end.output_tokens
        return math.ceil(self.chars / CHARS_PER_TOKEN)


@dataclass
class _Meter:
    """Stands between the asker and the model, and notes times and counts. It changes nothing."""

    model: Any
    calls: list[_Call] = field(default_factory=list)

    @property
    def name(self) -> str:
        return str(self.model.name)

    def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        return self.timed(self.model.stream(conversation, max_tokens=max_tokens), conversation)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing is read ahead here: it would be paid for and measured as nothing."""

    async def timed(
        self, pieces: AsyncGenerator[str | End, None], conversation: Conversation
    ) -> AsyncGenerator[str | End, None]:
        loop = asyncio.get_running_loop()
        call = _Call(loop.time(), conversation.tokens)
        self.calls.append(call)
        try:
            async with aclosing(pieces) as stream:
                async for piece in stream:
                    if isinstance(piece, End):
                        call.end = piece
                    elif piece:
                        call.first = loop.time() if call.first is None else call.first
                        call.chars += len(piece)
                    yield piece
        finally:
            call.ended = loop.time()


class _MeterHeld(_Meter):
    """The same for a model server that can hold the model to a form, so that the checker still asks so."""

    def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        held = self.model.stream_matching(conversation, max_tokens=max_tokens, pattern=pattern)
        return self.timed(held, conversation)


def _meter(model: Any) -> _Meter:
    return _MeterHeld(model) if isinstance(model, TakesPattern) else _Meter(model)


def _account(model: Any) -> Any:
    """Where the server's own client counts what a session costs, if the model has one."""
    for one in (model, getattr(model, "hosted", None)):
        account = getattr(one, "account", None)
        if isinstance(getattr(account, "spent", None), float):
            return account
    return None


@dataclass
class _Cost:
    """What the questions since ``begin`` cost: as the server counted it, or else by the price given."""

    model: Any
    price: Price | None
    purse: Spends | None
    before: float = 0.0

    def begin(self) -> None:
        account = _account(self.model)
        self.before = account.spent if account is not None else 0.0

    def of(self, calls: Sequence[_Call]) -> float | None:
        account = _account(self.model)
        if account is not None:
            # The server may settle a question a moment after its answer ended. Then the rest shows in the
            # next one, so the sum stays what was spent.
            usd: float | None = account.spent - self.before
        elif self.price is not None:
            usd = sum(self.price.of(c.prompt, c.cached, c.output) for c in calls)
        else:
            usd = None
        if self.purse is not None and usd:
            self.purse.add(usd)
        return usd


# ---- asking ------------------------------------------------------------------------------------


async def _ask(meter: _Meter, cost: _Cost, case: Case, index: int, question: Question) -> Asked:
    loop = asyncio.get_running_loop()
    hears = isinstance(meter.model, TakesAudio)
    if hears:
        quiet = without_words(question.conversation)
        heard = meter.model.stream_heard(quiet, question.audio, max_tokens=question.max_tokens)
        pieces = meter.timed(heard, quiet)
    else:
        pieces = meter.stream(question.conversation, max_tokens=question.max_tokens)
    lines, said, complete, error = LineAssembler(), "", False, ""
    step_at: float | None = None
    began, calls = loop.time(), len(meter.calls)
    cost.begin()
    try:
        async with aclosing(pieces) as stream:
            async for piece in stream:
                if isinstance(piece, End):
                    complete = piece.complete
                    continue
                said += piece
                if step_at is None and any(first_step(line, question.listed) for line in lines.feed(piece)):
                    step_at = loop.time()
        if step_at is None and any(
            first_step(line, question.listed) for line in lines.finish(complete=complete)
        ):
            step_at = loop.time()
    except ModelError as bad:
        error = str(bad) or type(bad).__name__
    mine = meter.calls[calls:]
    call = mine[-1] if mine else _Call(began, 0, ended=loop.time())
    got = read(said, complete=complete, listed=question.listed)
    return Asked(
        case=case.id,
        index=index,
        answer=said,
        complete=complete,
        error=error,
        ttft_s=None if call.first is None else call.first - began,
        first_step_s=None if step_at is None else step_at - began,
        total_s=loop.time() - began,
        prompt_tokens=call.prompt,
        cached_tokens=call.cached,
        output_tokens=call.output,
        estimated=not call.counted,
        usd=cost.of(mine),
        judged=judge(got, question.accept, earlier=question.earlier) if not error else NOTHING_RIGHT,
        heard=hears,
    )


#: A question without an answer: nothing was proposed, and nothing was right.
NOTHING_RIGHT = Judged(False, None, 0, 0, 0, 0, 0, 0, 0, True)


def _not_asked(case: Case, index: int) -> Asked:
    return Asked(case.id, index, "", False, LIMIT, None, None, 0.0, 0, 0, 0, True, None, NOTHING_RIGHT)


async def _check(meter: _Meter, cost: _Cost, check: CheckCase) -> Checked:
    checker, calls, error = Checker(meter), len(meter.calls), ""
    cost.begin()
    try:
        if check.told is None:
            found = await checker.check(check.before, check.after, dict(check.steps), check.goal)
        else:
            found = await checker.look(check.before, check.after, check.goal, check.told)
    except ModelError as bad:
        found, error = {}, str(bad) or type(bad).__name__
    said = {item: found[item].answer if item in found else "unsure" for item, _ in check.truth}
    mine = meter.calls[calls:]
    worked = [said[item] == "yes" for item, did in check.truth if did]
    not_worked = [said[item] == "no" for item, did in check.truth if not did]
    return Checked(
        case=check.id,
        answers=tuple(said.items()),
        items=len(check.truth),
        right=sum(worked) + sum(not_worked),
        unsure=sum(answer == "unsure" for answer in said.values()),
        false_yes=sum(said[item] == "yes" and not did for item, did in check.truth),
        false_no=sum(said[item] == "no" and did for item, did in check.truth),
        worked=(sum(worked), len(worked)),
        not_worked=(sum(not_worked), len(not_worked)),
        total_s=sum(c.ended - c.began for c in mine),
        prompt_tokens=sum(c.prompt for c in mine),
        output_tokens=sum(c.output for c in mine),
        estimated=not all(c.counted for c in mine),
        usd=cost.of(mine),
        error=error,
    )


def _check_not_asked(check: CheckCase) -> Checked:
    worked = sum(did for _, did in check.truth)
    return Checked(
        check.id, (), len(check.truth), 0, len(check.truth), 0, 0, (0, worked),
        (0, len(check.truth) - worked), 0.0, 0, 0, True, None, LIMIT,
    )  # fmt: skip


async def run_model(
    name: str,
    model: ActionModel | TakesAudio,
    cases: CaseSet,
    *,
    price: Price | None = None,
    roles: Sequence[str] = ROLES,
    purse: Spends | None = None,
    told: Callable[[str], None] | None = None,
) -> ModelRun:
    """Every question, one after the other, so that no answer waits for another.

    A question goes on from the accepted answers before it, whatever the model said to those. So one mistake
    does not spoil what comes after it, and every model is asked exactly the same.
    """
    asked: list[Asked] = []
    checked: list[Checked] = []
    no_audio = 0
    meter = _meter(model)

    def full() -> bool:
        return purse is not None and purse.full

    for case in cases.cases if "action" in roles else ():
        if isinstance(model, TakesAudio) and not all(q.audio for q in case.questions):
            no_audio += 1
            continue
        for index, question in enumerate(case.questions):
            cost = _Cost(model, price, purse)
            asked.append(
                _not_asked(case, index) if full() else await _ask(meter, cost, case, index, question)
            )
        if told is not None:
            told(f"{name}: {case.id}")
    checks = _meter(model.for_checks() if isinstance(model, PerSession) else model)
    for check in cases.checks if "check" in roles else ():
        cost = _Cost(checks.model, price, purse)
        checked.append(_check_not_asked(check) if full() else await _check(checks, cost, check))
        if told is not None:
            told(f"{name}: check {check.id}")
    return ModelRun(name, tuple(asked), tuple(checked), no_audio)


# ---- counting ----------------------------------------------------------------------------------


def nth(values: Sequence[float], share: float) -> float | None:
    """The value below which this share lies. ``None`` without values."""
    if not values:
        return None
    kept = sorted(values)
    return kept[min(len(kept) - 1, max(0, math.ceil(share * len(kept)) - 1))]


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


@dataclass(frozen=True)
class Summary:
    """One model over the whole set. Shares are given as counts, with what they are a share of."""

    name: str
    tasks: int
    first_steps_right: int
    tasks_right: int
    questions: int
    wrong_steps: int
    duplicate_steps: int
    missing_steps: int
    bad_lines: int
    guidance_cases: int
    guidance_steps: int  #: Steps that change something, proposed for a request only to be shown it.
    errors: int
    not_asked: int
    no_audio: int
    ttft_p50_s: float | None
    ttft_p95_s: float | None
    first_step_p50_s: float | None
    first_step_p95_s: float | None
    input_tokens_per_task: float | None
    output_tokens_per_task: float | None
    usd_per_task: float | None
    estimated: bool
    check_items: int
    checks_right: int
    check_unsure: int
    false_yes: int
    false_no: int
    worked_right: tuple[int, int]
    not_worked_right: tuple[int, int]
    check_p50_s: float | None
    usd_per_check: float | None
    usd_in_all: float | None
    second_share: float  #: In a pair: how often the stronger model was asked too.


def _usd(costs: Sequence[float | None]) -> float | None:
    known = [usd for usd in costs if usd is not None]
    return sum(known) if known else None


def _pairs(found: Sequence[tuple[int, int]]) -> tuple[int, int]:
    return sum(a for a, _ in found), sum(b for _, b in found)


def summarise(run: ModelRun, cases: CaseSet) -> Summary:
    """The numbers of the report."""
    kinds = {case.id: case for case in cases.cases}
    by_case: dict[str, list[Asked]] = {}
    for one in run.asked:
        by_case.setdefault(one.case, []).append(one)
    tasks = {name: found for name, found in by_case.items() if kinds[name].kind == "act"}
    guides = {name: found for name, found in by_case.items() if kinds[name].kind == "guide"}
    firsts = []
    for name, found in tasks.items():
        first = next((a for a in found if kinds[name].questions[a.index].accept), None)
        firsts.append(first is not None and bool(first.judged.first_right))
    of_tasks = [a for found in tasks.values() for a in found]
    answered = [a for a in run.asked if not a.error]
    done = [c for c in run.checked if c.error != LIMIT]
    in_all = _usd([*(a.usd for a in run.asked), *(c.usd for c in run.checked)])
    per_task = _usd([a.usd for a in of_tasks])
    seconds = sum(a.second for a in run.asked) + sum(c.second for c in run.checked)
    return Summary(
        name=run.name,
        tasks=len(tasks),
        first_steps_right=sum(firsts),
        tasks_right=sum(all(a.judged.right and not a.error for a in found) for found in tasks.values()),
        questions=len(run.asked),
        wrong_steps=sum(a.judged.wrong for a in of_tasks),
        duplicate_steps=sum(a.judged.duplicate for a in of_tasks),
        missing_steps=sum(a.judged.missing for a in of_tasks),
        bad_lines=sum(a.judged.bad_lines for a in run.asked),
        guidance_cases=len(guides),
        guidance_steps=sum(a.judged.changing for found in guides.values() for a in found),
        errors=sum(bool(a.error) and a.error != LIMIT for a in run.asked)
        + sum(bool(c.error) and c.error != LIMIT for c in run.checked),
        not_asked=sum(a.error == LIMIT for a in run.asked) + sum(c.error == LIMIT for c in run.checked),
        no_audio=run.no_audio,
        ttft_p50_s=nth([a.ttft_s for a in answered if a.ttft_s is not None], 0.5),
        ttft_p95_s=nth([a.ttft_s for a in answered if a.ttft_s is not None], 0.95),
        first_step_p50_s=nth([a.first_step_s for a in answered if a.first_step_s is not None], 0.5),
        first_step_p95_s=nth([a.first_step_s for a in answered if a.first_step_s is not None], 0.95),
        input_tokens_per_task=_mean([sum(a.prompt_tokens for a in found) for found in tasks.values()]),
        output_tokens_per_task=_mean([sum(a.output_tokens for a in found) for found in tasks.values()]),
        usd_per_task=None if per_task is None or not tasks else per_task / len(tasks),
        estimated=any(a.estimated for a in run.asked) or any(c.estimated for c in run.checked),
        check_items=sum(c.items for c in run.checked),
        checks_right=sum(c.right for c in run.checked),
        check_unsure=sum(c.unsure for c in run.checked),
        false_yes=sum(c.false_yes for c in run.checked),
        false_no=sum(c.false_no for c in run.checked),
        worked_right=_pairs([c.worked for c in run.checked]),
        not_worked_right=_pairs([c.not_worked for c in run.checked]),
        check_p50_s=nth([c.total_s for c in done if not c.error], 0.5),
        usd_per_check=None if (usd := _usd([c.usd for c in done])) is None or not done else usd / len(done),
        usd_in_all=in_all,
        second_share=seconds / max(1, len(run.asked) + len(run.checked)),
    )


__all__ = ["LIMIT", "ROLES", "Asked", "Checked", "ModelRun", "Price", "Summary", "run_model", "summarise"]
