"""How long the model takes when several people use it at once.

Each session replays a recorded talk with the server's own messages and new pictures. What is timed is what a
person waits for: from sending the newest picture or word to the end of the first line that the device can
carry out. In a real talk the right answer is mostly ``wait``, which is short and which nobody waits for.
So every question ends with an order to click on something that can be seen. An answer without a step has no
time.

As in the server, a new picture also starts a check of the step before it, at the same moment.
"""

from __future__ import annotations

import asyncio
import itertools
import random
from collections.abc import AsyncGenerator, Iterator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace

from maximus_server.checker import Checker
from maximus_server.conversation import Conversation, Message, Picture
from maximus_server.lines import BadLine, LineAssembler, parse_line
from maximus_server.messages import INPUT_KINDS
from maximus_server.models import ActionModel, End, ModelError
from maximus_server.prompt import quoted
from maximus_server.seeing import Frame
from maximus_server.testing.virtual import run_virtual

from .cases import Case
from .fake import FAKES, FakeModel
from .looks import placed
from .more_cases import FULL
from .run import run_case
from .world import HEIGHT, WIDTH, Look, State, remark

MAX_TOKENS = 64  #: Enough for several lines. Only the first is timed.
LEAST_S = 0.5  #: A question, its answer and the pause after it hardly take less than this.
TALK_TOKENS = 14_000  #: A talk is as long as the server lets it grow before it prepares a shorter one.


@dataclass(frozen=True)
class Level:
    """One way of asking."""

    sessions: int
    reuse: bool = True  #: Whether the model server can reuse what it read before.
    width: int = WIDTH
    height: int = HEIGHT
    seconds: float = 45.0
    rate: int = 0  #: Pictures a second from a live screen. 0: a new one comes a while after each answer.

    @property
    def name(self) -> str:
        """For the results."""
        how = f"feed{self.rate}" if self.rate else "reuse" if self.reuse else "anew"
        return f"{self.sessions}-{how}-{self.width}"


#: In the order of what matters most, in case the time runs out.
LEVELS = (
    Level(1, seconds=90),
    Level(4, seconds=90),
    Level(8, seconds=60),
    Level(2, seconds=60),
    Level(1, reuse=False),
    Level(4, reuse=False),
    Level(8, reuse=False),
    Level(2, reuse=False),
    Level(1, width=1920, height=1200),
    Level(1, width=2560, height=1600),
)

#: A live screen that always changes. The model gets the newest picture as soon as it has answered.
FEED = tuple(Level(n, seconds=30, rate=rate) for rate in (5, 10) for n in (1, 4))


@dataclass(frozen=True)
class LevelResult:
    """What was measured. Times are in milliseconds, one for each answer with a step."""

    level: str
    sessions: int
    reuse: bool
    width: int
    questions: int
    errors: int
    last_errors: int  #: How many of the last questions had no answer. Many mean that the server is gone.
    first_text_ms: tuple[float, ...]
    first_step_ms: tuple[float, ...]  #: To the end of the first line that the device can carry out.
    with_picture: tuple[bool, ...]  #: For each of these, whether the question brought a new picture.
    without_step: int  #: Answers that did not do what was clearly ordered.
    check_ms: tuple[float, ...]  #: The checks that ran beside the questions.
    prompt_tokens: int
    cached_share: float | None
    output_tokens: int
    rate: int = 0
    passed_over: int = 0  #: Pictures of a feed that came and went while the model was busy.


@dataclass(frozen=True)
class Talk:
    """A long conversation. Every message of the person's side is a question to the model."""

    whole: Conversation
    #: For each picture, by its number, what can be clicked on it.
    controls: Mapping[int, tuple[str, ...]] = field(default_factory=dict)

    def orders(self, seed: int) -> Iterator[Conversation]:
        """The same questions, each with an order at its end."""
        chosen = random.Random(seed)
        for question in self.questions():
            shown = _pictures(question)
            labels = self.controls.get(shown[-1].number, ()) if shown else ()
            yield _with_order(question, chosen.choice(labels)) if labels else question

    def feed(self, seed: int) -> Iterator[Conversation]:
        """Only the questions that bring a new picture."""
        return (q for q in self.orders(seed) if _pictures(Conversation(q.messages[-1:])))

    def questions(self) -> Iterator[Conversation]:
        """The conversation as it was each time that the model was asked."""
        messages = self.whole.messages
        for n, message in enumerate(messages):
            if message.role == "user":
                yield Conversation(messages[: n + 1])

    def marked(self, mark: str) -> Talk:
        """The same talk with pictures that no other session has."""
        return replace(self, whole=Conversation(tuple(_marked(m, mark) for m in self.whole.messages)))


def _pictures(conversation: Conversation) -> list[Picture]:
    return [p for m in conversation.messages for p in m.parts if isinstance(p, Picture)]


def _with_order(question: Conversation, label: str) -> Conversation:
    *before, newest = question.messages
    order = f"typed: {quoted(f'click {label}')}"
    return Conversation((*before, replace(newest, parts=(*newest.parts, order))))


def _marked(message: Message, mark: str) -> Message:
    return replace(
        message, parts=tuple(_repaint(p, mark) if isinstance(p, Picture) else p for p in message.parts)
    )


def _repaint(picture: Picture, mark: str) -> Picture:
    return replace(picture, data=remark(picture.data, f"{mark}/{picture.number}"))


class _Recorder(FakeModel):
    """Answers rightly, and keeps what it was asked last."""

    last = Conversation()
    answer = ""

    def controls(self) -> dict[int, tuple[str, ...]]:
        """What can be clicked on each picture."""
        shown = {n: self._case.app.view(state) for n, state in self._frames.items()}
        return {n: tuple(i.label for i in items if i.role != "text") for n, items in shown.items()}

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        checking = conversation.messages[0].text.startswith("You compare")
        if not checking:
            self.last, self.answer = conversation, ""
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            if not checking and isinstance(piece, str):
                self.answer += piece
            yield piece


def _case_talk(case: Case) -> tuple[Conversation, dict[int, tuple[str, ...]]]:
    kept: list[_Recorder] = []

    def make(c: Case, frames: dict[int, State], seed: int) -> _Recorder:
        kept.append(_Recorder(c, frames, FAKES["good"], seed))
        return kept[-1]

    run_virtual(run_case(case, make))  # type: ignore[arg-type]
    return kept[0].last.add("assistant", kept[0].answer or "wait"), kept[0].controls()


def record(seed: int, look: Look | None = None, tokens: int = TALK_TOKENS) -> Talk:
    """Joins the talks of several cases, as if one person had asked for one thing after another."""
    cases = random.Random(seed).sample(FULL, len(FULL))
    whole = Conversation()
    controls: dict[int, tuple[str, ...]] = {}
    number = 0
    for case in cases:
        part, shown = _case_talk(placed(case, look) if look else case)
        messages = part.messages if not whole.messages else part.messages[1:]
        numbered = []
        for message in messages:
            parts = []
            for p in message.parts:
                if isinstance(p, Picture):
                    number += 1
                    controls = {**controls, number: shown[p.number]}
                    p = replace(p, number=number)
                parts.append(p)
            numbered.append(replace(message, parts=tuple(parts)))
        whole = Conversation((*whole.messages, *numbered))
        if whole.tokens > tokens:
            break
    return Talk(whole, controls)


def unlike_any_other(conversation: Conversation, mark: object) -> Conversation:
    """The same question with another beginning, so that nothing read before can be reused."""
    first = conversation.messages[0]
    return Conversation(
        (replace(first, parts=(f"Session {mark}.", *first.parts)), *conversation.messages[1:])
    )


@dataclass
class _Notes:
    asked: int = 0
    errors: int = 0
    last_errors: int = 0
    first_text: tuple[float, ...] = ()
    first_step: tuple[float, ...] = ()
    picture: tuple[bool, ...] = ()
    without_step: int = 0
    checks: tuple[float, ...] = ()
    prompt: int = 0
    cached: int = 0
    output: int = 0
    counted: bool = False
    passed_over: int = 0


async def run_level(
    model: ActionModel,
    level: Level,
    *,
    seconds: float | None = None,
    questions: int = 400,
    pause: float = 0.4,
    run: str = "",
    grace: float = 10.0,
    talks: Sequence[Sequence[Talk]] | None = None,
) -> LevelResult:
    """Keeps ``level.sessions`` talks going until enough was asked or the time is up.

    ``pause`` is about how long a person or a screen takes until there is something new. A question that has
    no answer ``grace`` seconds after the end counts as an error.
    """
    talks = talks or await asyncio.to_thread(prepare, level, run)
    notes = _Notes()
    loop = asyncio.get_running_loop()
    end = loop.time() + (level.seconds if seconds is None else seconds)

    async def session(number: int, beside: asyncio.TaskGroup) -> None:
        rest = random.Random(number)
        await asyncio.sleep(pause * rest.random())  # people do not start together
        feed = _Feed(level.rate or 1)
        for turn in itertools.count():
            ready = talks[number]
            again = f"{run}/{level.name}/{number}/{turn}"
            talk = ready[turn] if turn < len(ready) else await asyncio.to_thread(ready[0].marked, again)
            seed = 1000 * number + turn
            for question in talk.feed(seed) if level.rate else talk.orders(seed):
                if notes.asked >= questions or loop.time() >= end:
                    return
                notes.asked += 1
                asked = (
                    question
                    if level.reuse
                    else unlike_any_other(question, f"{run}/{level.name}/{notes.asked}")
                )
                if level.rate:
                    await _ask(model, asked, notes, end + grace)
                    notes.passed_over += await feed.next()
                    continue
                beside.create_task(_check(model, question, notes, end + grace))
                await _ask(model, asked, notes, end + grace)
                await asyncio.sleep(pause * rest.uniform(0.5, 1.5))

    async with asyncio.TaskGroup() as group:
        for n in range(level.sessions):
            group.create_task(session(n, group))
    return LevelResult(
        level=level.name,
        sessions=level.sessions,
        reuse=level.reuse,
        width=level.width,
        questions=notes.asked,
        errors=notes.errors,
        last_errors=notes.last_errors,
        first_text_ms=notes.first_text,
        first_step_ms=notes.first_step,
        with_picture=notes.picture,
        without_step=notes.without_step,
        check_ms=notes.checks,
        prompt_tokens=notes.prompt,
        cached_share=round(notes.cached / notes.prompt, 4) if notes.counted and notes.prompt else None,
        output_tokens=notes.output,
        rate=level.rate,
        passed_over=notes.passed_over,
    )


def prepare(level: Level, run: str) -> list[list[Talk]]:
    """The talks of each session. This takes a while, so it is done before anything is timed.

    When a talk is over, the session has it again with other pictures. With the same ones, the model server
    would know even the newest picture already, and every model would look faster than it is.
    """
    look = None if level.width == WIDTH else Look(width=level.width, height=level.height)
    found = []
    for n in range(level.sessions):
        talk = record(n, look)
        asked = sum(1 for _ in (talk.feed(0) if level.rate else talk.questions()))
        rounds = 1 + int(level.seconds * (level.rate or 1 / LEAST_S) / asked)
        found.append([talk.marked(f"{run}/{level.name}/{n}/{turn}") for turn in range(rounds)])
    return found


class _Feed:
    """Pictures that come at a fixed pace. The model gets the newest, and the others pass."""

    def __init__(self, rate: int) -> None:
        self._every = 1 / rate
        self._began = asyncio.get_running_loop().time()
        self._shown = 0

    async def next(self) -> int:
        """Waits until there is a picture that was not asked about. Returns how many passed unseen."""
        now = asyncio.get_running_loop().time()
        newest = int((now - self._began) / self._every + 1e-6)
        if newest <= self._shown:
            newest = self._shown + 1
            await asyncio.sleep(max(0.0, self._began + newest * self._every - now))
        passed = newest - self._shown - 1
        self._shown = newest
        return passed


async def _ask(model: ActionModel, question: Conversation, notes: _Notes, until: float) -> None:
    loop = asyncio.get_running_loop()
    began = loop.time()
    lines, text_at, lined, step_at = LineAssembler(), None, False, None
    try:
        async with (
            asyncio.timeout_at(until),
            aclosing(model.stream(question, max_tokens=MAX_TOKENS)) as pieces,
        ):
            async for piece in pieces:
                if isinstance(piece, End):
                    ready = lines.finish(complete=piece.complete)
                    notes.prompt += piece.prompt_tokens or 0
                    notes.cached += piece.cached_tokens or 0
                    notes.output += piece.output_tokens or 0
                    notes.counted |= piece.cached_tokens is not None
                else:
                    text_at = text_at or loop.time()
                    ready = lines.feed(piece)
                lined = lined or bool(ready)
                if step_at is None and any(map(_is_step, ready)):
                    step_at = loop.time()
    except (ModelError, TimeoutError):
        notes.errors += 1
        notes.last_errors += 1
        return
    notes.last_errors = 0
    if text_at is None or not lined:
        notes.errors += 1  # an answer without a whole line is of no use to the person
        return
    if step_at is None:
        notes.without_step += 1  # that is a mistake, and says nothing about the speed
        return
    notes.first_text = (*notes.first_text, round((text_at - began) * 1000, 1))
    notes.first_step = (*notes.first_step, round((step_at - began) * 1000, 1))
    newest = question.messages[-1].parts
    notes.picture = (*notes.picture, any(isinstance(part, Picture) for part in newest))


def _is_step(line: str) -> bool:
    try:
        action = parse_line(line).action
    except BadLine:
        return False
    return action is not None and action.kind in INPUT_KINDS


async def _check(model: ActionModel, question: Conversation, notes: _Notes, until: float) -> None:
    """Asks whether the step before the newest picture worked, if there is one. A failure is no result."""
    if not any(isinstance(part, Picture) for part in question.messages[-1].parts):
        return
    *_, before, after = (None, *_pictures(question))
    if before is None:
        return
    frames = [Frame(p.number, 0, 1, p.media_type, p.data) for p in (before, after)]
    loop = asyncio.get_running_loop()
    began = loop.time()
    try:
        async with asyncio.timeout_at(until):
            await Checker(model).check(frames[0], frames[1], {"a1": 'click "Bar"'}, "make it a bar chart")
    except (ModelError, TimeoutError):
        return  # the questions beside it show whether the server is gone
    notes.checks = (*notes.checks, round((loop.time() - began) * 1000, 1))
