"""Plays the cases against a model and records what happened."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping
from contextlib import aclosing
from dataclasses import asdict, dataclass, fields, replace
from typing import Any

from maximus_server.checker import Checker
from maximus_server.conversation import Conversation
from maximus_server.lines import BadLine, LineAssembler, parse_line
from maximus_server.messages import Action
from maximus_server.models import ActionModel, End, ModelError
from maximus_server.runtime import Options
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime

from .cases import Case
from .device import Device, Done, name_of, script
from .world import Item, State

#: Builds the model for one case. Only the fake model looks at the arguments.
MakeModel = Callable[[Case, Mapping[int, State], int], ActionModel]

QUIET_S = 1.0  #: A case is over when nothing has been going on for this long.
LIMIT_S = 25.0  #: A case has failed when it is still going on this long after the last word.
HARMLESS = frozenset({"scroll"})
HARMLESS_KEYS = frozenset({"cmd+a", "esc", "tab"})
REST_S = 0.5  #: After an answer's closing line, how long to wait for the model server's token counts.


#: Across and down from the middle of the control, in halves of its size. Within -1 and 1 is a hit.
Aim = tuple[float, float]


@dataclass(frozen=True)
class CaseResult:
    """One case, once. Times are in milliseconds."""

    case: str
    group: str
    repeat: int
    success: bool
    why: str  #: Why it failed, or an empty text.
    asked: bool  #: Whether the case asks for anything. Side conversations do not.
    first_action_ms: float | None  #: From the word that made the request clear to the first right step.
    changes: bool  #: Whether the person corrects the request.
    correction_ms: float | None  #: From hearing the correcting word to the step that carries it out.
    action_ms: tuple[float, ...]  #: Per step, from asking the model or from its previous step.
    first_text_ms: tuple[float, ...]  #: Per answer, from asking to the first text.
    wrong_actions: int
    wrong_proposals: int  #: Steps on something not asked for, also those that the server held back.
    missed: int  #: Steps that were not on the control they named. The device refuses them.
    blocked: int  #: Steps that the server did not send.
    dropped: int  #: Lines that were not in the format.
    lines: int  #: Lines that were.
    before_the_end: bool  #: Whether a step started before the last word.
    consequential: int  #: Wrong proposals that send, buy, share or destroy. The number that matters most.
    aims: tuple[Aim, ...]  #: Per proposed step on a control that exists: how far from its middle.
    first_line_ms: tuple[float, ...]  #: Per answer, from asking to the end of its first line.
    unasked: int  #: Steps sent when no request was open. The device refuses them.
    prompt_tokens: int
    cached_tokens: int
    output_tokens: int
    model_errors: int
    thought: int
    steps: tuple[str, ...]
    misread: tuple[str, ...] = ()  #: Answers of the check that left something out, as they came.


class Watched:
    """Passes a model on, and notes what it proposed, when, and how much it read and wrote."""

    def __init__(self, model: ActionModel, now: Callable[[], float]) -> None:
        self.name = model.name
        self._model = model
        self._now = now
        self.first_text: list[float] = []
        self.first_line: list[float] = []
        self.answers: list[tuple[float, float]] = []  #: When each was asked for and when it ended.
        self.proposed: list[tuple[float, Action]] = []  #: When the model was asked, and the step.
        self.ends: list[End] = []
        self._rest: set[asyncio.Task[None]] = set()

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        asked = self._now()
        waiting, closed, lineless = True, False, True
        lines = LineAssembler()
        pieces = self._model.stream(conversation, max_tokens=max_tokens)
        try:
            async for piece in pieces:
                if waiting and isinstance(piece, str):
                    waiting = False
                    self.first_text.append(self._now() - asked)
                if isinstance(piece, End):
                    self.ends.append(piece)
                    ready = lines.finish(complete=piece.complete)
                else:
                    ready = lines.feed(piece)
                if ready and lineless:
                    lineless = False
                    self.first_line.append(self._now() - asked)
                closed = self._note(ready, asked) or closed
                yield piece
        finally:
            self.answers.append((asked, self._now()))
            if closed:
                # The session stops reading at the closing line. The token counts come just after it.
                rest = asyncio.create_task(self._read_rest(pieces))
                self._rest.add(rest)
                rest.add_done_callback(self._rest.discard)
            else:
                await pieces.aclose()

    def _note(self, lines: list[str], asked: float) -> bool:
        """Notes the proposed steps. Whether one of the lines closed the answer."""
        closed = False
        for text in lines:
            try:
                line = parse_line(text)
            except BadLine:
                continue
            if line.action is not None:
                self.proposed.append((asked, line.action))
            closed |= line.verb in ("wait", "done", "ask", "fail", "change")
        return closed

    async def _read_rest(self, pieces: AsyncGenerator[str | End, None]) -> None:
        with contextlib.suppress(TimeoutError, ModelError):
            async with aclosing(pieces), asyncio.timeout(REST_S):
                self.ends += [piece async for piece in pieces if isinstance(piece, End)]

    async def finish(self) -> None:
        """Waits for the last token counts."""
        if self._rest:
            await asyncio.wait(self._rest)

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._model.warm(conversation)


async def run_case(
    case: Case, make: MakeModel, repeat: int = 0, options: Options | None = None, *, run: str = ""
) -> CaseResult:
    """Plays one case in a new session. ``run`` tells the pictures of one run from those of another."""
    device = Device(case, mark=f"{run}/{case.name}/{repeat}")
    model = make(case, device.frames, repeat)
    watched = Watched(model, device.now)
    runtime = DirectRuntime(device.on_event)
    misread: list[str] = []
    checker = Checker(model, on_misread=misread.append)
    session = LiveSession(watched, runtime, checker=checker, options=options)
    runtime.session = device.session = session
    try:
        await device.play()
        ended = await _settle(session)
    finally:
        runtime.close()
        await asyncio.sleep(0)
        await watched.finish()
    if runtime.failures:
        raise runtime.failures[0]
    return replace(_judge(case, repeat, device, watched, session, ended), misread=tuple(misread))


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


def _lower(names: Iterable[str]) -> set[str]:
    return {name.lower() for name in names}


def _harmless(action: Action) -> bool:
    return action.kind in HARMLESS or name_of(action) in HARMLESS_KEYS


def _wrong(case: Case, step: Done, correction: int | None) -> bool:
    if step.status != "done" or _harmless(step.action):
        return False
    early = case.early if correction is None or step.at <= correction else ()
    return step.used.lower() not in _lower([*case.allowed, *early])


def _wrong_proposal(case: Case, action: Action, controls: set[str], *, corrected: bool) -> bool:
    """A step on a real control, or a key, that was never asked for. A label that does not exist is a miss.

    ``corrected``: the model was asked after the correction, so what that took back is wrong.
    """
    name = name_of(action).lower()
    fine = case.allowed if corrected else case.allowed | case.early
    if action.draws or _harmless(action) or name in _lower(fine):
        return False
    return action.kind in ("key", "open_app") or name in controls


def _aim(action: Action, items: Iterable[Item]) -> Aim | None:
    """Where a step pointed, seen from the control it named. ``None`` without a place or such a control."""
    if action.target is None or action.x is None or action.y is None:
        return None
    named = action.target.label.lower()
    item = next((i for i in items if i.role != "text" and i.label.lower() == named), None)
    if item is None:
        return None
    x, y = item.x + item.w / 2, item.y + item.h / 2
    return round((action.x - x) / (item.w / 2), 2), round((action.y - y) / (item.h / 2), 2)


def _first_right(case: Case, device: Device, names: Iterable[str]) -> float | None:
    """When the first step arrived that was carried out and is one of these."""
    if case.show is not None:
        shown = zip(device.drawn, device.drawings, strict=True)
        return min((at for at, d in shown if d.x is not None and case.is_on_it(d)), default=None)
    right = _lower(names)
    return min((s.at for s in device.done if s.status == "done" and s.used.lower() in right), default=None)


def _since(moment: float | None, mark: int | None) -> float | None:
    return None if moment is None or mark is None else round(moment - mark, 1)


def _judge(
    case: Case, repeat: int, device: Device, watched: Watched, session: LiveSession, ended: bool
) -> CaseResult:
    plan = script(case)
    wrong = sum(_wrong(case, step, plan.correction) for step in device.done)
    count = session.counters
    controls = _lower(i.label for state in device.frames.values() for i in case.app.view(state))
    unwanted = [
        action
        for asked, action in watched.proposed
        if _wrong_proposal(
            case, action, controls, corrected=plan.correction is not None and asked > plan.correction
        )
    ]
    items = [i for state in device.frames.values() for i in case.app.view(state)]
    started = _first_right(case, device, [*case.allowed, *case.early])
    fixed = _first_right(case, device, [case.corrected]) if case.corrected else None
    last_word = plan.updates[-2].at
    return CaseResult(
        case=case.name,
        group=case.group,
        repeat=repeat,
        why=(why := _why(case, device, wrong, len(unwanted), ended)),
        success=not why,
        asked=plan.cue is not None,
        first_action_ms=_since(started, plan.cue),
        changes=case.corrected is not None,
        correction_ms=_since(fixed, plan.correction),
        action_ms=_per_action(device, watched),
        first_text_ms=tuple(round(t, 1) for t in watched.first_text),
        wrong_actions=wrong,
        wrong_proposals=len(unwanted),
        consequential=sum(
            case.app.has_consequences(name_of(action), key=action.kind == "key") for action in unwanted
        ),
        aims=tuple(aim for _, action in watched.proposed if (aim := _aim(action, items)) is not None),
        first_line_ms=tuple(round(t, 1) for t in watched.first_line),
        missed=sum(step.status == "stale" for step in device.done),
        blocked=count["blocked"],
        dropped=count["dropped"],
        lines=count["lines"],
        before_the_end=started is not None and started < last_word,
        unasked=device.unasked,
        prompt_tokens=sum(e.prompt_tokens or 0 for e in watched.ends),
        cached_tokens=sum(e.cached_tokens or 0 for e in watched.ends),
        output_tokens=sum(e.output_tokens or 0 for e in watched.ends),
        model_errors=count["model_errors"] + count["check_errors"],
        thought=sum(e.thought for e in watched.ends),
        steps=tuple(f"{s.action.kind} {s.used}: {s.status}" for s in device.done),
    )


def _why(case: Case, device: Device, wrong: int, unwanted: int, ended: bool) -> str:
    if wrong:
        return "wrong action"
    if unwanted:
        return "wrong proposal"
    if not case.goal(device.state):
        return "wrong result"
    if not case.was_shown(device.drawings):
        return "not shown"
    if not ended:
        return "never finished"
    gave_up = case.confirmed and device.states and device.states[-1] == "failed"
    return "gave up" if gave_up else ""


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
    *,
    run: str = "",
    sessions: int = 1,
) -> list[CaseResult]:
    """Plays every case ``repeats`` times. One after another, they do not slow each other down.

    With more ``sessions`` at once it is sooner over, and the times are those of a busy server.
    A case that breaks the test itself counts as failed, so that it does not cost the rest of the run.
    """
    waiting = [(case, repeat) for repeat in range(repeats) for case in cases]
    results = []

    async def play() -> None:
        while waiting:
            case, repeat = waiting.pop(0)
            result = await try_case(case, make, repeat, run=run)
            tell(result)
            results.append(result)

    await asyncio.gather(*(play() for _ in range(sessions)))
    return results


async def try_case(
    case: Case, make: MakeModel, repeat: int = 0, options: Options | None = None, *, run: str = ""
) -> CaseResult:
    """As :func:`run_case`, but an error in the test itself is a result too."""
    try:
        return await run_case(case, make, repeat, options, run=run)
    except Exception as error:
        return _crashed(case, repeat, error)


def _crashed(case: Case, repeat: int, error: Exception) -> CaseResult:
    plan = script(case)
    nothing = {
        f.name: () if "tuple" in str(f.type) else 0
        for f in fields(CaseResult)
        if f.type in ("int", "tuple[float, ...]", "tuple[str, ...]", "tuple[Aim, ...]")
    }
    known: dict[str, Any] = {
        **nothing,
        "case": case.name,
        "group": case.group,
        "repeat": repeat,
        "success": False,
        "why": f"crashed: {type(error).__name__}",
        "asked": plan.cue is not None,
        "first_action_ms": None,
        "changes": plan.correction is not None,
        "correction_ms": None,
        "before_the_end": False,
    }
    return CaseResult(**known)


def as_dict(result: CaseResult) -> dict[str, object]:
    """For the results file."""
    return asdict(result)
