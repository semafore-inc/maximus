"""How long a request waits for the model: until its first token, and until the first step is sent.

Only times and counts are kept and written to the log, and nothing of what was said or shown.
"""

from __future__ import annotations

import logging
import statistics
from collections.abc import AsyncGenerator, Iterable
from contextlib import aclosing
from dataclasses import dataclass, replace
from typing import Any

from . import messages as m
from .models import End, ModelError
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .steady import Steady

log = logging.getLogger("maximus.speed")
asked = logging.getLogger("maximus.speed.question")

KEEP = 200  #: Requests of one session for :meth:`Timed.speeds`.


@dataclass(frozen=True)
class _Request:
    """The times of one request, in seconds on the loop's clock."""

    task: str
    asked: float  #: When the model was asked for the first time.
    questions: int = 1
    token: float | None = None  #: When it first wrote something.
    step: float | None = None  #: When the first step was sent.
    since_words: float | None = None  #: From the last word before that step.
    picture_age: float | None = (
        None  #: Of the newest picture at a question. The oldest, if there were several.
    )

    @property
    def to_token(self) -> float | None:
        return None if self.token is None else self.token - self.asked

    @property
    def to_step(self) -> float | None:
        return None if self.step is None else self.step - self.asked


class Timed(Steady):
    """Takes the times. Questions while the server only watches the screen do not count."""

    _timed: _Request | None = None
    _times: tuple[_Request, ...] = ()
    _picture_numbers: dict[str, Any] | None = None  #: Of the last question, until they are sent.

    async def _pieces(self) -> AsyncGenerator[str | End, None]:
        if self._look is not None or self.task is None:
            async with aclosing(super()._pieces()) as pieces:
                async for piece in pieces:
                    yield piece
            return
        timed, name = self._timed, self.task.id
        if timed is not None and timed.task != name:
            self._tell_times("broken off")
            timed = None
        timed = replace(timed, questions=timed.questions + 1) if timed else _Request(name, self._now())
        age = self.frames.age(self._now())
        self._timed = replace(timed, picture_age=_oldest(timed.picture_age, age))
        self._tell_question(age)
        async with aclosing(super()._pieces()) as pieces:
            async for piece in pieces:
                if self._timed is not None and self._timed.token is None and not isinstance(piece, End):
                    self._timed = replace(self._timed, token=self._now())
                yield piece

    def _tell_question(self, age: float | None) -> None:
        """How fresh the picture of this question is: to the log, and to the device for the person to see."""
        if age is None:
            return
        pictures = self.frames.pace(self._now())
        held = self._take_waits()
        asked.info(
            "a question: picture age %s, %d pictures in the last second, held by: %s",
            _ms(age),
            pictures,
            held,
        )
        # Only the work itself may send while it runs, so this waits for what the model writes first.
        self._picture_numbers = m.speed_message(self.epoch, pictures, round(age * 1000))

    def _read(self, raw: str, turn: Turn, publish: Publish) -> None:
        self._send_numbers(publish)
        super()._read(raw, turn, publish)

    async def _model_failed(self, error: ModelError, publish: Publish) -> None:
        self._send_numbers(publish)
        await super()._model_failed(error, publish)

    def _send_numbers(self, publish: Publish) -> None:
        numbers, self._picture_numbers = self._picture_numbers, None
        if numbers is not None and numbers["epoch"] == self.epoch:
            publish(m.SPEED, numbers)

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        before = self.counters["actions"]
        super()._send(action, frame, publish)
        timed = self._timed
        if timed is not None and timed.step is None and self.counters["actions"] > before:
            now = self._now()
            self._timed = replace(timed, step=now, since_words=now - self._last_words)

    def _end_task(self, how: str) -> None:
        self._tell_times(how)
        super()._end_task(how)

    def _start_clean(self) -> None:
        self._tell_times("given up")  # nothing is left to tell if it has ended in another way
        super()._start_clean()

    def _tell_times(self, how: str) -> None:
        timed, self._timed = self._timed, None
        if timed is None:
            return
        self._times = (*self._times, timed)[-KEEP:]
        log.info(
            "a request (%s): first token %s, first step %s, %s after the last word, %d questions, "
            "picture age %s",
            how, _ms(timed.to_token), _ms(timed.to_step), _ms(timed.since_words), timed.questions,
            _ms(timed.picture_age),
        )  # fmt: skip

    def speeds(self) -> str:
        """The middle and the slowest of this session, with a request that is still open."""
        self._tell_times("left open")
        token, step = _both(t.to_token for t in self._times), _both(t.to_step for t in self._times)
        age = _both(t.picture_age for t in self._times)
        return f"{len(self._times)} requests, first token {token}, first step {step}, picture age {age}"


def _oldest(before: float | None, now: float | None) -> float | None:
    return max((age for age in (before, now) if age is not None), default=None)


def _ms(seconds: float | None) -> str:
    return "none" if seconds is None else f"{seconds * 1000:.0f} ms"


def _both(found: Iterable[float | None]) -> str:
    known = [seconds for seconds in found if seconds is not None]
    return f"{_ms(statistics.median(known))} (slowest {_ms(max(known))})" if known else "none"
