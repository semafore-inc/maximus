"""How long the model takes when several people use it at once.

Each session replays a recorded talk with the server's own messages and new pictures. What is timed is what a
person waits for: from sending the newest picture or word to the end of the first line of the answer, which is
the first step that the device can carry out.
"""

from __future__ import annotations

import asyncio
import itertools
import random
from collections.abc import AsyncGenerator, Iterator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace

from maximus_server.conversation import Conversation, Message, Picture
from maximus_server.lines import LineAssembler
from maximus_server.models import ActionModel, End, ModelError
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

    @property
    def name(self) -> str:
        """For the results."""
        return f"{self.sessions}-{'reuse' if self.reuse else 'anew'}-{self.width}"


#: In the order of what matters most, in case the time runs out.
LEVELS = (
    Level(1, seconds=90),
    Level(4, seconds=60),
    Level(8, seconds=60),
    Level(2, seconds=60),
    Level(1, reuse=False),
    Level(4, reuse=False),
    Level(8, reuse=False),
    Level(2, reuse=False),
    Level(1, width=1920, height=1200),
    Level(1, width=2560, height=1600),
)


@dataclass(frozen=True)
class LevelResult:
    """What was measured. Times are in milliseconds, one for each answered question."""

    level: str
    sessions: int
    reuse: bool
    width: int
    questions: int
    errors: int
    last_errors: int  #: How many of the last questions had no answer. Many mean that the server is gone.
    first_text_ms: tuple[float, ...]
    first_line_ms: tuple[float, ...]
    with_picture: tuple[bool, ...]  #: For each of these, whether the question brought a new picture.
    prompt_tokens: int
    cached_share: float | None
    output_tokens: int


@dataclass(frozen=True)
class Talk:
    """A long conversation. Every message of the person's side is a question to the model."""

    whole: Conversation

    def questions(self) -> Iterator[Conversation]:
        """The conversation as it was each time that the model was asked."""
        messages = self.whole.messages
        for n, message in enumerate(messages):
            if message.role == "user":
                yield Conversation(messages[: n + 1])

    def marked(self, mark: str) -> Talk:
        """The same talk with pictures that no other session has."""
        return Talk(Conversation(tuple(_marked(m, mark) for m in self.whole.messages)))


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

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        checking = conversation.messages[0].text.startswith("You compare")
        if not checking:
            self.last, self.answer = conversation, ""
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            if not checking and isinstance(piece, str):
                self.answer += piece
            yield piece


def _case_talk(case: Case) -> Conversation:
    kept: list[_Recorder] = []

    def make(c: Case, frames: dict[int, State], seed: int) -> _Recorder:
        kept.append(_Recorder(c, frames, FAKES["good"], seed))
        return kept[-1]

    run_virtual(run_case(case, make))  # type: ignore[arg-type]
    return kept[0].last.add("assistant", kept[0].answer or "wait")


def record(seed: int, look: Look | None = None, tokens: int = TALK_TOKENS) -> Talk:
    """Joins the talks of several cases, as if one person had asked for one thing after another."""
    cases = random.Random(seed).sample(FULL, len(FULL))
    whole = Conversation()
    number = 0
    for case in cases:
        part = _case_talk(placed(case, look) if look else case)
        messages = part.messages if not whole.messages else part.messages[1:]
        numbered = []
        for message in messages:
            parts = []
            for p in message.parts:
                if isinstance(p, Picture):
                    number += 1
                    p = replace(p, number=number)
                parts.append(p)
            numbered.append(replace(message, parts=tuple(parts)))
        whole = Conversation((*whole.messages, *numbered))
        if whole.tokens > tokens:
            break
    return Talk(whole)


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
    first_line: tuple[float, ...] = ()
    picture: tuple[bool, ...] = ()
    prompt: int = 0
    cached: int = 0
    output: int = 0
    counted: bool = False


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

    async def session(number: int) -> None:
        rest = random.Random(number)
        await asyncio.sleep(pause * rest.random())  # people do not start together
        for turn in itertools.count():
            ready = talks[number]
            again = f"{run}/{level.name}/{number}/{turn}"
            talk = ready[turn] if turn < len(ready) else await asyncio.to_thread(ready[0].marked, again)
            for question in talk.questions():
                if notes.asked >= questions or loop.time() >= end:
                    return
                notes.asked += 1
                asked = (
                    question
                    if level.reuse
                    else unlike_any_other(question, f"{run}/{level.name}/{notes.asked}")
                )
                await _ask(model, asked, notes, end + grace)
                await asyncio.sleep(pause * rest.uniform(0.5, 1.5))

    await asyncio.gather(*(session(n) for n in range(level.sessions)))
    return LevelResult(
        level=level.name,
        sessions=level.sessions,
        reuse=level.reuse,
        width=level.width,
        questions=notes.asked,
        errors=notes.errors,
        last_errors=notes.last_errors,
        first_text_ms=notes.first_text,
        first_line_ms=notes.first_line,
        with_picture=notes.picture,
        prompt_tokens=notes.prompt,
        cached_share=round(notes.cached / notes.prompt, 4) if notes.counted and notes.prompt else None,
        output_tokens=notes.output,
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
        rounds = 1 + int(level.seconds / (LEAST_S * sum(1 for _ in talk.questions())))
        found.append([talk.marked(f"{run}/{level.name}/{n}/{turn}") for turn in range(rounds)])
    return found


async def _ask(model: ActionModel, question: Conversation, notes: _Notes, until: float) -> None:
    loop = asyncio.get_running_loop()
    began = loop.time()
    lines, text_at, line_at = LineAssembler(), None, None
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
                if ready and line_at is None:
                    line_at = loop.time()
    except (ModelError, TimeoutError):
        notes.errors += 1
        notes.last_errors += 1
        return
    notes.last_errors = 0
    if text_at is None or line_at is None:
        notes.errors += 1  # an answer without a whole line is of no use to the person
        return
    notes.first_text = (*notes.first_text, round((text_at - began) * 1000, 1))
    notes.first_line = (*notes.first_line, round((line_at - began) * 1000, 1))
    newest = question.messages[-1].parts
    notes.picture = (*notes.picture, any(isinstance(part, Picture) for part in newest))
