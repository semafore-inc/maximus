"""How much a question to the model holds, and how much of it is new: ``python -m bench.questions``.

A model server can reuse what it has read only from the start of a question up to the first byte that
differs. So this plays requests against the real session, keeps every question as it would be sent, and
compares each with the one before it. ``--as-before`` and ``--keep`` try other options.

The clock jumps ahead, and no model is asked. The simulators send a few bytes in place of a picture, so each
picture counts as one of ``PICTURE_BYTES`` here, and gets as many names of controls as a small window has.
How long a real model takes for a question is not known here.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import random
import statistics
from collections.abc import AsyncGenerator, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from itertools import pairwise
from typing import Any

from bench import everyday
from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.controls import Control, Controls
from maximus_server.conversation import CHARS_PER_TOKEN, PICTURE_TOKENS, Conversation, Picture
from maximus_server.models import End, as_openai
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.runtime import Options
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

PICTURE_BYTES = 180_000  #: Of a JPEG picture of a whole screen, before it is written as text.
NAMES = 16
AT = (1, 5, 10, 20, 40, 100)  #: Which questions of a request the table shows.


@dataclass(frozen=True)
class Held:
    """What one question held. ``shared`` counts from its start, as far as the one before was the same."""

    messages: int
    pictures: int
    size: int
    tokens: int
    shared_size: int
    shared_tokens: int
    broke: str  #: The kind of part at which the two differ, if the older one did not simply go on.

    @property
    def anew(self) -> int:
        """Tokens that nobody has read before."""
        return self.tokens - self.shared_tokens


def _tokens(part: object) -> int:
    if isinstance(part, Picture):
        return PICTURE_TOKENS
    text = part.text if isinstance(part, Controls) else str(part)
    return int(len(text) / CHARS_PER_TOKEN) + 1


def _flat(talk: Conversation) -> list[tuple[str, object]]:
    """Its parts in order, each with whose they are. A role between two parts belongs to the second."""
    return [(f"{number}{one.role}", part) for number, one in enumerate(talk.messages) for part in one.parts]


def _kind(part: object) -> str:
    return type(part).__name__.lower() if not isinstance(part, str) else "text"


def compare(before: Conversation | None, now: Conversation) -> Held:
    """What this question holds, next to the one before it."""
    older, parts = _flat(before) if before is not None else [], _flat(now)
    pairs = enumerate(zip(older, parts, strict=False))
    same = next((n for n, (a, b) in pairs if a != b), min(len(older), len(parts)))
    was, sent = b"".join(as_openai(before)) if before else b"", b"".join(as_openai(now))
    return Held(
        len(now.messages),
        now.pictures,
        len(sent),
        sum(_tokens(part) for _, part in parts),
        _common(was, sent),
        sum(_tokens(part) for _, part in parts[:same]) + _begun(older[same:], parts[same:]),
        _kind(older[same][1]) if same < len(older) else "",
    )


def _begun(older: Sequence[tuple[str, object]], parts: Sequence[tuple[str, object]]) -> int:
    """Tokens at the start of the first part that differs. A list of what happened grows at its end."""
    if not older or not parts or older[0][0] != parts[0][0]:
        return 0
    was, now = older[0][1], parts[0][1]
    if not (isinstance(was, str) and isinstance(now, str)):
        return 0
    return int(_common(was.encode(), now.encode()) / CHARS_PER_TOKEN)


def _common(a: bytes, b: bytes) -> int:
    """How many bytes are the same from the start."""
    low, high = 0, min(len(a), len(b))
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if a[:middle] == b[:middle] else (low, middle - 1)
    return low


# ---- playing -----------------------------------------------------------------------------------


class _Keeps:
    """Stands in front of a made-up model and keeps the questions that are no checks."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.name = inner, inner.name
        self.kept: list[Conversation] = []

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        if conversation.messages[0].text != CHECK_PROMPT:
            self.kept.append(conversation)
        async for piece in self.inner.stream(conversation, max_tokens=max_tokens):
            yield piece

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""


def _names(number: int) -> tuple[Control, ...]:
    """What a small window has. A few names change with each picture, as lists and counters do."""
    fixed = [Control(f"Control number {n}", "button", 50 * n, 40) for n in range(NAMES - 4)]
    return (*fixed, *(Control(f"Row {number} {n}", "row", 300, 100 * n) for n in range(4)))


class _Names(everyday._Computer):
    """The same computer, which also sends the names of the controls in each picture."""

    def _send(self, done: int, changed: tuple[int, int, int, int]) -> None:
        if self.session is not None:  # before the picture, as a fast Mac does
            self.session.controls(m.Names(self.session.epoch, self.shown + 1, _names(self.shown + 1)))
        super()._send(done, changed)


def _real(talk: Conversation) -> Conversation:
    """With pictures of the size that a screen has."""

    def part(one: Any) -> Any:
        if not isinstance(one, Picture):
            return one
        return replace(one, data=_bytes_of(one.number))

    return Conversation(tuple(replace(m, parts=tuple(map(part, m.parts))) for m in talk.messages))


_made: dict[int, bytes] = {}


def _bytes_of(number: int) -> bytes:
    if number not in _made:
        _made[number] = random.Random(number).randbytes(PICTURE_BYTES)
    return _made[number]


async def questions(task: everyday.Task, options: Options, *, times: int = 1) -> list[Conversation]:
    """Every question of the last of ``times`` requests in one session."""
    computer = _Names(task)
    model = _Keeps(everyday._Knows(task, computer.looks, computer.after))
    runtime = DirectRuntime(computer.on_event)
    session = LiveSession(model, runtime, checker=Checker(model), options=options)
    runtime.session = computer.session = session
    for _ in range(times):
        computer.done, computer.ended = 0, ""
        computer.over.clear()
        computer.show()
        model.kept.clear()
        session.typed(m.Typed(session.epoch, task.words))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(computer.over.wait(), 1000)
        if computer.done < len(task.lines) or computer.wrong or computer.ended != "done":
            raise RuntimeError(f"the simulator did not finish {task.kind}: {computer.ended}")
        await asyncio.sleep(3)
    runtime.close()
    return list(model.kept)


def _steps(count: int) -> everyday.Task:
    """A long request: one step after each picture."""
    lines = (f'click {100 + n % 8 * 100} {100 + n * 7 % 800} row "Item {n}"' for n in range(count))
    return everyday.Task(f"{count} steps", "tidy up every item in the list", everyday._each(*lines))


def held(talks: Iterable[Conversation]) -> list[Held]:
    """Each question next to the one before it."""
    real = [_real(talk) for talk in talks]
    return [compare(None, real[0]), *(compare(a, b) for a, b in pairwise(real))] if real else []


def table(name: str, all_held: Sequence[Held]) -> str:
    """The chosen questions, and the mean of all but the first."""
    lines = [
        f"| {name} | Messages | Pictures | KB | Tokens | Same as before, KB | Tokens anew | Breaks at |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for number in (n for n in AT if n <= len(all_held)):
        h = all_held[number - 1]
        lines.append(
            f"| question {number} | {h.messages} | {h.pictures} | {h.size / 1000:.0f} | {h.tokens} "
            f"| {h.shared_size / 1000:.0f} | {h.anew} | {h.broke or '-'} |"
        )
    rest = all_held[1:]
    if rest:
        mean = partial(_mean, rest)
        breaks = sum(bool(h.broke) for h in rest)
        lines.append(
            f"| **mean of 2 to {len(all_held)}** | {mean('messages'):.1f} | {mean('pictures'):.2f} "
            f"| {mean('size') / 1000:.0f} | {mean('tokens'):.0f} | {mean('shared_size') / 1000:.0f} "
            f"| {mean('anew'):.0f} | {breaks} of {len(rest)} |"
        )
    return "\n".join(lines)


def _mean(rest: Sequence[Held], name: str) -> float:
    return float(statistics.mean(getattr(h, name) for h in rest))


def main(argv: Sequence[str] | None = None) -> None:
    """Prints a table for a short request, a long one, and one late in a session."""
    parser = argparse.ArgumentParser(prog="python -m bench.questions", description=main.__doc__)
    parser.add_argument("--keep", type=int, default=Options().keep_pictures, help="how many earlier pictures")
    parser.add_argument("--answers", type=int, default=Options().keep_answers, help="until it begins anew")
    parser.add_argument("--as-before", action="store_true", help="a new conversation after three pictures")
    args = parser.parse_args(argv)
    kept = Options(max_alone=1000, keep_pictures=args.keep, keep_answers=args.answers)
    options = replace(kept, keep_pictures=3, keep_words=False, history_step=0) if args.as_before else kept
    for task, times, name in ((_steps(20), 1, "20 steps"), (_steps(103), 1, "103 steps"),
                              (_steps(20), 4, "20 steps, 4th request")):  # fmt: skip
        print(table(name, held(run_virtual(questions(task, options, times=times)))), end="\n\n")


if __name__ == "__main__":
    main()
