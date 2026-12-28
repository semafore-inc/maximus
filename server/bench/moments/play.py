"""Plays one request against a real session, on a clock that jumps ahead."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import Any

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.runtime import Options
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime

from ..short import targets
from .computer import Computer
from .conditions import Conditions, Draws
from .knows import Knows
from .requests import Request
from .speech import BETWEEN_S, Sound, hear, sounds

START_S = 1.0  #: The first word.
LIMIT_S = 90.0
QUIET_S = 3.0  #: So long after the end, a step too many would still show.
STOPPED_AS = "failed"  #: How the server ends a request that the person gave up. It shows nothing with it.


@dataclass(frozen=True)
class Try:
    """How one request went. Times are in milliseconds. ``None`` is what never happened."""

    request: str
    conditions: str
    seed: int
    right: int
    needed: int
    unwanted: int  #: Steps that nobody had asked for, or that were done already.
    early: int  #: Steps that the person took back only after they had run.
    late: int  #: Steps that ran although the person had taken them back.
    ended: str
    first_ms: float | None  #: From the end of the last word that the first step needs, until it is done.
    after_speech_ms: float | None  #: The same from the end of all words. Below 0, it was done before that.
    react_ms: tuple[float | None, ...]  #: Later steps: since the screen shows all that this one needs.
    total_ms: float | None  #: From the end of all words until the server says that it is finished.
    said_stop: bool
    stop_ms: float | None  #: From the end of that word until the device drops what is left.
    after_stop: int  #: Steps done after the end of that word.
    questions: int  #: To the model, without checks.
    checks: int
    dropped: int  #: Questions that were taken back before they were answered.
    empty: int  #: Answers that led to nothing.
    #: What the server itself measured for each request of the try, as a real session logs it: the numbers
    #: of :class:`~maximus_server.waits.Waited`. Its clock starts when a word has arrived there.
    waited: tuple[Mapping[str, Any], ...] = ()

    @property
    def finished(self) -> bool:
        """Whether all of it was done, nothing else, and the server said so.

        If stopped: the server gave the request up, the device dropped the rest, and nothing ran after the
        word. A request that only ended early, as done or with a question, was not stopped.
        """
        if self.said_stop:
            gave_up = self.ended == STOPPED_AS and self.stop_ms is not None
            return gave_up and not (self.unwanted or self.after_stop) and self.right < self.needed
        return self.right == self.needed and not (self.unwanted or self.late) and self.ended == "done"


async def play(request: Request, conditions: Conditions, seed: int, name: str = "") -> Try:
    """Speaks the request, and carries out what the server sends.

    With an odd ``seed``, the computer also sends the names of the controls, and the model writes references.
    """
    draws = Draws(f"{request.name}/{seed}")
    computer = Computer(request, conditions, draws)
    if seed % 2:
        wrong = (request.wrong,) if request.wrong is not None else ()
        computer.controls = targets(step.line for step in (*request.steps, *wrong))
    model = Knows(request, conditions, draws, computer.looks, computer.after)
    runtime = DirectRuntime(computer.on_event)
    session = LiveSession(model, runtime, checker=Checker(model), options=Options())
    runtime.session = computer.session = session
    loop = asyncio.get_running_loop()
    computer.tell(lambda one: one.view(m.View(one.epoch, m.LIVE)))
    computer.begin()
    clock = asyncio.ensure_future(computer.tick(conditions.clock)) if conditions.clock else None
    spoken = sounds(request.says, loop.time() + START_S)
    computer.taken_back = _end_of(spoken, request.until) if request.until else float("inf")
    over = _speak(computer, spoken, conditions, draws)
    others = sounds(request.beside, spoken[-1][-1].end + BETWEEN_S)
    over = max(over, _speak(computer, others, conditions, draws, first=len(spoken) + 1))
    said_stop: float | None = None
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(LIMIT_S):
            if request.stops_after is not None:
                await _until(computer, lambda: computer.right >= (request.stops_after or 0) or computer.over)
                if computer.over:
                    raise TimeoutError  # it gave up before that
                said = sounds(("stop",), loop.time() + 0.1)
                said_stop = said[0][0].end
                over = _speak(computer, said, conditions, draws, first=len(spoken) + 1)
            await asyncio.sleep(max(0.0, over - loop.time()))
            await _until_it_stays_over(computer)
    ended = computer.ended_at if computer.over else loop.time()
    await asyncio.sleep(QUIET_S)
    if clock is not None:
        clock.cancel()
    runtime.close()
    await asyncio.sleep(0)
    if runtime.failures:
        raise runtime.failures[0]
    session.waits()  # closes a request that is still open
    how = _judge(name, seed, computer, model, spoken, ended, said_stop)
    return replace(how, waited=tuple(one.numbers() for one in session.waited))


async def _until(computer: Computer, fits: Callable[[], bool]) -> None:
    while not fits():
        computer.news.clear()
        await computer.news.wait()


async def _until_it_stays_over(computer: Computer) -> None:
    """A question about somebody else's "stop" is taken back by itself, and then the work goes on."""
    while True:
        await _until(computer, lambda: computer.over)
        ended = computer.ended_at
        await asyncio.sleep(QUIET_S)
        if computer.over and computer.ended_at == ended:
            return


def _speak(
    computer: Computer,
    spoken: Sequence[Sequence[Sound]],
    conditions: Conditions,
    draws: Draws,
    *,
    first: int = 1,
) -> float:
    """Sends the words when they are heard. Returns when the last of them has gone out."""
    loop, last = asyncio.get_running_loop(), 0.0
    for number, said in enumerate(spoken, first):
        loop.call_at(said[0].start, _begins, computer, number)
        for at, update in hear(said, f"u{number}", conditions, draws):
            loop.call_at(at, _heard, computer, update)
            last = max(last, at)
    return last + 0.001


def _begins(computer: Computer, number: int) -> None:
    computer.hears_voice(number)
    computer.tell(lambda session: session.control(m.Control(session.epoch, "asked", number, "speech")))


def _heard(computer: Computer, update: m.WordUpdate) -> None:
    computer.speaking = not update.final
    computer.tell(partial(_pass_on, update=update))


def _pass_on(session: LiveSession, update: m.WordUpdate) -> None:
    session.heard(update)


def _end_of(spoken: Sequence[Sequence[Sound]], word: str) -> float:
    return next(sound.end for said in spoken for sound in said if sound.text == word)


def _ms(until: float | None, since: float) -> float | None:
    return None if until is None else round((until - since) * 1000, 1)


def _judge(
    name: str,
    seed: int,
    computer: Computer,
    model: Knows,
    spoken: Sequence[Sequence[Sound]],
    ended: float,
    said_stop: float | None,
) -> Try:
    request, acted = computer.request, computer.acted
    first = acted[0] if acted else None
    quiet = spoken[-1][-1].end
    told = None
    if said_stop is not None:
        told = next((at for at in computer.dropped_at if at >= said_stop), None)
    return Try(
        request=request.name,
        conditions=name,
        seed=seed,
        right=computer.right,
        needed=len(request.steps),
        unwanted=computer.unwanted,
        early=computer.early,
        late=computer.late,
        ended=computer.ended,
        first_ms=_ms(first, _end_of(spoken, request.steps[0].after)),
        after_speech_ms=_ms(first, quiet),
        react_ms=_reactions(computer, spoken) if said_stop is None else (),
        total_ms=_ms(ended, quiet) if computer.ended == "done" else None,
        said_stop=said_stop is not None,
        stop_ms=_ms(told, said_stop) if said_stop is not None else None,
        after_stop=sum(at > said_stop for at in computer.all_acted) if said_stop is not None else 0,
        questions=model.asked,
        checks=model.checks,
        dropped=model.dropped,
        empty=model.empty,
    )


def _reactions(computer: Computer, spoken: Sequence[Sequence[Sound]]) -> tuple[float | None, ...]:
    """For each later step that needed a new picture: since that showed, and since its words were said."""
    times: list[float | None] = []
    for number, step in enumerate(computer.request.steps[1:], 1):
        if step.same_look:
            continue
        shown = computer.ready.get(number)
        done = computer.acted[number] if number < len(computer.acted) else None
        times.append(None if shown is None else _ms(done, max(shown, _end_of(spoken, step.after))))
    return tuple(times)
