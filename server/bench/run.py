"""Plays the cases against a model and records what happened."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping
from contextlib import aclosing
from dataclasses import asdict, dataclass

from maximus_server.checker import Checker
from maximus_server.conversation import Conversation
from maximus_server.models import ActionModel, End
from maximus_server.runtime import Options
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime

from .cases import Case
from .device import Device, Done, script
from .world import State

#: Builds the model for one case. Only the fake model looks at the arguments.
MakeModel = Callable[[Case, Mapping[int, State], int], ActionModel]

QUIET_S = 1.0  #: A case is over when nothing has been going on for this long.
LIMIT_S = 25.0  #: A case has failed when it is still going on this long after the last word.
HARMLESS = frozenset({"scroll"})


@dataclass(frozen=True)
class CaseResult:
    """One case, once. Times are in milliseconds."""

    case: str
    group: str
    repeat: int
    success: bool
    why: str  #: Why it failed, or an empty text.
    first_action_ms: float | None  #: From hearing the word that made the request clear.
    correction_ms: float | None  #: From hearing the correcting word to the first step after it.
    action_ms: tuple[float, ...]  #: Per step, from asking the model or from its previous step.
    first_text_ms: tuple[float, ...]  #: Per answer, from asking to the first text.
    wrong_actions: int
    missed: int  #: Steps that were not on the control they named. The device refuses them.
    blocked: int  #: Steps that the server did not send.
    dropped: int  #: Lines that were not in the format.
    lines: int  #: Lines that were.
    before_the_end: bool  #: Whether a step started before the last word.
    unasked: int  #: Steps sent when no request was open. The device refuses them.
    prompt_tokens: int
    cached_tokens: int
    output_tokens: int
    model_errors: int
    thought: int
    steps: tuple[str, ...]


class Watched:
    """Passes a model on and notes when it was asked and when it began to answer."""

    def __init__(self, model: ActionModel, now: Callable[[], float]) -> None:
        self.name = model.name
        self._model = model
        self._now = now
        self.first_text: list[float] = []
        self.answers: list[tuple[float, float]] = []  #: When each was asked for and when it ended.

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        asked = self._now()
        waiting = True
        try:
            async with aclosing(self._model.stream(conversation, max_tokens=max_tokens)) as pieces:
                async for piece in pieces:
                    if waiting and isinstance(piece, str):
                        waiting = False
                        self.first_text.append(self._now() - asked)
                    yield piece
        finally:
            self.answers.append((asked, self._now()))

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._model.warm(conversation)


async def run_case(
    case: Case, make: MakeModel, repeat: int = 0, options: Options | None = None
) -> CaseResult:
    """Plays one case in a new session."""
    device = Device(case)
    model = make(case, device.frames, repeat)
    watched = Watched(model, device.now)
    runtime = DirectRuntime(device.on_event)
    session = LiveSession(watched, runtime, checker=Checker(model), options=options)
    runtime.session = device.session = session
    try:
        await device.play()
        ended = await _settle(session)
    finally:
        runtime.close()
        await asyncio.sleep(0)
    if runtime.failures:
        raise runtime.failures[0]
    return _judge(case, repeat, device, watched, session, ended)


async def _settle(session: LiveSession) -> bool:
    """Waits until the request is over. False when it never is."""
    loop = asyncio.get_running_loop()
    limit, quiet = loop.time() + LIMIT_S, 0.0
    while loop.time() < limit:
        await asyncio.sleep(0.05)
        quiet = quiet + 0.05 if session.task is None else 0.0
        if quiet >= QUIET_S:
            return True
    return False


def _wrong(case: Case, step: Done, correction: int | None) -> bool:
    if step.status != "done" or step.action.kind in HARMLESS:
        return False
    names = {n.lower() for n in case.allowed}
    if correction is None or step.at <= correction:
        names |= {n.lower() for n in case.early}
    return step.used.lower() not in names


def _judge(
    case: Case, repeat: int, device: Device, watched: Watched, session: LiveSession, ended: bool
) -> CaseResult:
    plan = script(case)
    wrong = sum(_wrong(case, step, plan.correction) for step in device.done)
    count = session.counters
    started = min(device.first.values(), default=None)
    last_word = plan.updates[-2].at
    return CaseResult(
        case=case.name,
        group=case.group,
        repeat=repeat,
        why=(why := _why(case, device, wrong, ended)),
        success=not why,
        first_action_ms=None if started is None or plan.cue is None else round(started - plan.cue, 1),
        correction_ms=_after_correction(device, plan.correction),
        action_ms=_per_action(device, watched),
        first_text_ms=tuple(round(t, 1) for t in watched.first_text),
        wrong_actions=wrong,
        missed=sum(step.status == "stale" for step in device.done),
        blocked=count["blocked"],
        dropped=count["dropped"],
        lines=count["lines"],
        before_the_end=started is not None and started < last_word,
        unasked=device.unasked,
        prompt_tokens=count["prompt_tokens"],
        cached_tokens=count["cached_tokens"],
        output_tokens=count["output_tokens"],
        model_errors=count["model_errors"] + count["check_errors"],
        thought=count["thought"],
        steps=tuple(f"{s.action.kind} {s.used}: {s.status}" for s in device.done),
    )


def _why(case: Case, device: Device, wrong: int, ended: bool) -> str:
    if wrong:
        return "wrong action"
    if not case.goal(device.state):
        return "wrong result"
    if not case.was_shown(device.drawings):
        return "not shown"
    if not ended:
        return "never finished"
    return "gave up" if device.states and device.states[-1] == "failed" else ""


def _after_correction(device: Device, correction: int | None) -> float | None:
    if correction is None:
        return None
    later = [step.at for step in device.done if step.at >= correction]
    return round(min(later) - correction, 1) if later else None


def _per_action(device: Device, watched: Watched) -> tuple[float, ...]:
    """Leaves out steps that the server held until the end of a sentence: that wait is not the model's."""
    times: list[float] = []
    previous = 0.0
    for step in device.done:
        asked = [start for start, end in watched.answers if start < step.at <= end]
        if asked:
            times.append(round(step.at - max(asked[-1], previous), 1))
        previous = step.at
    return tuple(times)


async def run_all(
    cases: Iterable[Case],
    make: MakeModel,
    repeats: int,
    tell: Callable[[CaseResult], None] = lambda _: None,
) -> list[CaseResult]:
    """Plays every case ``repeats`` times, one after another, so that they do not slow each other down."""
    results = []
    for repeat in range(repeats):
        for case in cases:
            result = await run_case(case, make, repeat)
            tell(result)
            results.append(result)
    return results


def as_dict(result: CaseResult) -> dict[str, object]:
    """For the results file."""
    return asdict(result)
