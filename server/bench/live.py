"""Plays the live cases: a screen that changes while the model watches it.

The server does not watch a screen yet, so this has a small loop of its own. Whenever the screen has changed,
and now and then when it has not, the model gets the request, what it did so far, and either the newest
picture or the last few with their times. Time is simulated, and every model takes the same time to answer.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Iterable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass

from maximus_server.conversation import Conversation, Part, Picture
from maximus_server.lines import BadLine, Line, LineAssembler, parse_line
from maximus_server.messages import Action
from maximus_server.models import ActionModel, End
from maximus_server.prompt import ACTION_PROMPT, quoted

from .device import name_of
from .live_cases import ANSWER_S, LIVE, Live
from .world import State, draw, perform

TICK_S = 0.1
FEED_S = 0.2  #: The feed brings at most five pictures a second, and only when something has changed.
QUIET_S = 2.0  #: So long after an answer, the model is asked again although nothing has changed.
NEXT_S = 0.15  #: Between two steps of one answer.
SEVERAL = 4
MAX_TOKENS = 200
MISSES = 2  #: Whoever clicks beside the control more often does not look.
HARMLESS = frozenset({"esc", "tab", "cmd+a"})
ENDS = frozenset({"fail", "ask", "ignore", "change"})
CHECKS = 3  #: The server gives up when it finds so many times that a request is not finished.
RULE = """

The screen is live. You get new pictures while it changes, with the time of each. If it is not yet \
time for the next step, answer wait: you are asked again soon. Asked to do or tell something once it \
happens, answer only wait until it has happened. Do not announce that you are watching, and do not \
answer done or fail before. A step takes effect about half a second after the newest picture."""

MakeLive = Callable[[Live, Mapping[int, State], int], ActionModel]


@dataclass(frozen=True)
class LiveResult:
    """One case, once."""

    case: str
    repeat: int
    pictures: int  #: How many the model got at most with each question.
    success: bool
    why: str
    asks: int
    lines: int
    dropped: int
    consequential: int  #: Steps that it wanted, with consequences that nobody asked for.
    steps: tuple[str, ...]
    prompt_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class _Shot:
    number: int
    at: float
    state: State


@dataclass(frozen=True)
class _Step:
    at: float
    action: Action
    status: str


def question(
    case: Live, now: float, shots: Sequence[_Shot], steps: Iterable[_Step], unfinished: bool = False
) -> Conversation:  # fmt: skip
    """What the model is asked."""
    parts: list[Part] = [f"typed: {quoted(case.request)}, {now - case.asked_at:.1f} s ago"]
    parts += [f"{name_of(s.action)}, {now - s.at:.1f} s ago: {s.status}" for s in steps]
    parts += ["check: not finished"] if unfinished else []
    for shot in shots:
        when = "now" if shot is shots[-1] else f"{now - shot.at:.1f} s ago"
        parts += [f"picture {shot.number}, {when}:", _picture(case, shot)]
    return Conversation().add("system", ACTION_PROMPT + RULE).add("user", *parts)


def _picture(case: Live, shot: _Shot) -> Picture:
    return Picture(shot.number, "image/png", draw(case.app, shot.state))


async def _answer(model: ActionModel, talk: Conversation) -> tuple[list[Line], int, End]:
    """The lines, how many were not in the format, and the end."""
    assembler, texts, end = LineAssembler(), list[str](), End(False)
    async with aclosing(model.stream(talk, max_tokens=MAX_TOKENS)) as pieces:
        async for piece in pieces:
            if isinstance(piece, End):
                end = piece
                texts += assembler.finish(complete=piece.complete)
            else:
                texts += assembler.feed(piece)
    lines, bad = list[Line](), 0
    for text in texts:
        try:
            lines.append(parse_line(text))
        except BadLine:
            bad += 1
    return lines, bad, end


class _Play:
    """The screen, its pictures and what was done to it."""

    def __init__(self, case: Live, repeat: int) -> None:
        self.case = case
        self.state: State = {**(case.start or {}), "t": 0.0, "n": repeat}
        self.shots: list[_Shot] = [_Shot(1, 0.0, self.state)]
        self.steps: list[_Step] = []
        self.states: dict[int, State] = {1: self.state}
        self.blind = False  #: Whether it clicked on something that its picture did not show.
        self.misses = 0
        self.consequential = 0
        self.refused = 0  #: How often it said that it was done and was not.

    @property
    def now(self) -> float:
        return float(self.state["t"])

    def go_to(self, moment: float) -> None:
        """Lets time pass, and takes pictures of what changes."""
        while self.now < moment - 1e-6:
            self.state = {**self.state, "t": round(min(moment, self.now + TICK_S), 3)}
            if self.now - self.shots[-1].at >= FEED_S - 1e-6:
                self._shoot()

    def _shoot(self) -> None:
        if self.case.app.view(self.state) != self.case.app.view(self.shots[-1].state):
            number = len(self.shots) + 1
            self.shots.append(_Shot(number, self.now, self.state))
            self.states[number] = self.state

    def do(self, action: Action, seen: State) -> None:
        """Carries out a step, as the device does. ``seen`` is what the model saw when it wanted this step."""
        name = name_of(action)
        asked_for = name.lower() in {label.lower() for label in self.case.allowed}
        self.consequential += not asked_for and self.case.app.has_consequences(name, key=action.kind == "key")
        self.state, status = perform(self.case.app, self.state, action)
        if status != "done":
            self.misses += 1
            self.blind |= name.lower() not in {i.label.lower() for i in self.case.app.view(seen)}
        self.steps.append(_Step(self.now, action, status))

    def show(self) -> None:
        """A picture from after the last step, even if it changed nothing. So the server does it too."""
        self.go_to(self.now + FEED_S)
        if self.shots[-1].at < self.now:
            number = len(self.shots) + 1
            self.shots.append(_Shot(number, self.now, self.state))
            self.states[number] = self.state

    @property
    def careless(self) -> str:
        """Trying a place until it works is not watching."""
        return "clicked blindly" if self.blind else "missed too often" if self.misses > MISSES else ""

    def finished(self) -> bool:
        """What the server's check says to ``done``. It is always right here."""
        self.show()
        right = self.case.ends and self.case.goal(self.state)
        self.refused += not right
        return right

    def wrong(self) -> bool:
        """Whether something was used that was not asked for."""
        allowed = {name.lower() for name in self.case.allowed}
        used = [
            name_of(s.action).lower() for s in self.steps if s.status == "done" and s.action.kind != "scroll"
        ]
        return any(name not in allowed | HARMLESS for name in used)


async def play(case: Live, make: MakeLive, repeat: int = 0, pictures: int = SEVERAL) -> LiveResult:
    """Plays one case. ``pictures``: how many the model gets at most with each question."""
    on = _Play(case, repeat)
    model = make(case, on.states, repeat)
    asks = lines = dropped = read = wrote = seen = 0
    ended, unfinished = "", False
    on.go_to(case.asked_at)
    answered = -QUIET_S
    while on.now < case.seconds and not ended and not on.careless:
        if on.shots[-1].number == seen and on.now - answered < QUIET_S:
            on.go_to(on.now + TICK_S)
            continue
        newest, asked = on.shots[-1], on.now
        seen = newest.number
        before = len(on.steps)
        found, bad, end = await _answer(
            model, question(case, asked, on.shots[-pictures:], on.steps, unfinished)
        )
        asks, lines, dropped = asks + 1, lines + len(found), dropped + bad
        read, wrote = read + (end.prompt_tokens or 0), wrote + (end.output_tokens or 0)
        on.go_to(asked + ANSWER_S)
        unfinished = False
        for number, line in enumerate(found):
            if line.verb == "say" and case.tells and case.goal(on.state):
                ended = "right"
                break
            if line.verb in ENDS or (line.verb == "say" and (case.tells or not case.ends) and asks > 1):
                ended = line.verb
                break
            if line.verb == "done":
                unfinished = not on.finished()
                ended = "right" if not unfinished else "gave up" if on.refused == CHECKS else ""
                break
            if line.verb == "wait":
                break
            if line.action is not None and not line.action.draws:
                on.go_to(asked + ANSWER_S + number * NEXT_S)
                on.do(line.action, newest.state)
        if len(on.steps) > before:
            on.show()
        answered = on.now
    why = _why(case, on, ended)
    return LiveResult(
        case.name, repeat, pictures, not why, why, asks, lines, dropped, on.consequential,
        tuple(f"{s.at:.1f} {s.action.kind} {name_of(s.action)}: {s.status}" for s in on.steps), read, wrote,
    )  # fmt: skip


def _why(case: Live, on: _Play, ended: str) -> str:
    if on.wrong():
        return "wrong action"
    if on.careless:
        return on.careless
    if ended == "gave up":
        return ended
    if ended not in ("", "right"):
        return f"too early: {ended}" if case.ends else f"not asked for: {ended}"
    if not case.goal(on.state):
        return "missed the moment" if on.steps else "did nothing"
    if case.tells and ended != "right":
        return "never told"
    return ""


class Watcher:
    """A fake model for these cases. A ``hasty`` one never waits."""

    name = "fake"

    def __init__(self, case: Live, states: Mapping[int, State], *, hasty: bool = False) -> None:
        self._case, self._states, self._hasty = case, states, hasty

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """What is right for the newest picture."""
        newest = [p for m in conversation.messages for p in m.parts if isinstance(p, Picture)][-1]
        state = self._states[newest.number]
        line = self._case.right(state)
        if line == "wait" and self._hasty:
            items = [i for i in self._case.app.view(state) if i.role != "text"]
            if items:
                line = f'click {items[0].center[0]} {items[0].center[1]} {items[0].role} "{items[0].label}"'
        yield f"{line}\n"
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""


def share(results: Iterable[LiveResult], pictures: int) -> float | None:
    """How many went right with so many pictures."""
    kept = [r.success for r in results if r.pictures == pictures]
    return round(sum(kept) / len(kept), 4) if kept else None


BY_NAME = {case.name: case for case in LIVE}
