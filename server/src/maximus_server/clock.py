"""Where the time of each step goes: from the picture that it was planned on to the picture that shows it.

It keeps times and counts, and nothing of what was said, shown or written. The device tells on its own clock
when it took a picture. How far that clock is from ours comes from the picture that was fastest to arrive, so
the way of a picture is told as how much slower it was than that one.
"""

from __future__ import annotations

import logging
import statistics
from collections.abc import AsyncGenerator, Iterable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace
from itertools import pairwise

from . import messages as m
from .models import End
from .runtime import Publish
from .seeing import Frame
from .speed import Timed
from .tasks import Step

log = logging.getLogger("maximus.clock")

KEEP = 400  #: Steps of one session.


@dataclass(frozen=True)
class Beat:
    """The times of one step, in seconds on the server's clock."""

    step: str
    task: str
    kind: str
    place: int  #: 1 for the first step of an answer, 2 for the next one.
    taken: float  #: When the device took the picture that the step was planned on.
    came: float  #: When that picture arrived.
    asked: float  #: When the model was asked.
    token: float  #: When it began to write.
    sent: float
    ended: float | None = None  #: When the device's answer arrived.
    status: str = "sent"
    shown: float | None = None  #: When the device took the first picture that looks different.
    shown_came: float | None = None
    # What the device tells, on our clock. A device that does not tell leaves these out.
    arrived: float | None = None  #: When the step came to it.
    approved: float | None = None  #: When the person said yes, if they were asked.
    began: float | None = None  #: When it began with the input.
    input_over: float | None = None

    @property
    def spans(self) -> Mapping[str, float]:
        """The parts one after the other, in milliseconds. A part that is not known yet is left out."""
        marks = (
            ("picture on its way", self.taken, self.came),
            ("until the question", self.came, self.asked),
            ("until the first word", self.asked, self.token),
            ("until the step is sent", self.token, self.sent),
            *self._at_the_device(),
            ("until it shows", self.ended, self.shown),
            ("that picture on its way", self.shown, self.shown_came),
        )
        return {name: (b - a) * 1000 for name, a, b in marks if a is not None and b is not None}

    def _at_the_device(self) -> tuple[tuple[str, float | None, float | None], ...]:
        """From the step's sending until the answer, as far as the device tells."""
        if self.arrived is None:
            return (("until its result", self.sent, self.ended),)
        way = ("step on its way", self.sent, self.arrived)
        gave_up = self.status == "unknown"  # its end is when the device stopped waiting for the app
        if gave_up or self.began is None or self.input_over is None:
            return (way, ("until its result", self.arrived, self.ended))
        ready = self.arrived if self.approved is None else self.approved
        return (
            way,
            ("until the person's yes", self.arrived, self.approved),
            ("until it begins", ready, self.began),
            ("the input", self.began, self.input_over),
            ("its result on its way", self.input_over, self.ended),
        )

    @property
    def reaction(self) -> float | None:
        """From the picture until the device had made the input, in milliseconds, without a wait for a yes."""
        if self.ended is None or self.status != "done":
            return None
        waited = 0.0 if self.approved is None or self.arrived is None else self.approved - self.arrived
        return (self.ended - self.taken - waited) * 1000


@dataclass(frozen=True)
class _Question:
    asked: float
    token: float | None = None
    steps: int = 0


class Clocked(Timed):
    """Takes the times of the steps. Nothing waits for it, and nothing is decided by it."""

    _beats: tuple[Beat, ...] = ()
    _question_times: _Question | None = None
    _offset: tuple[int, float] | None = None  #: The connection, and our clock less the device's, in seconds.

    @property
    def beats(self) -> tuple[Beat, ...]:
        """The steps of this session, oldest first."""
        return self._beats

    async def _pieces(self) -> AsyncGenerator[str | End, None]:
        self._question_times = mine = _Question(self._now())
        async with aclosing(super()._pieces()) as pieces:
            async for piece in pieces:
                if mine.token is None and not isinstance(piece, End):
                    self._question_times = mine = replace(mine, token=self._now())
                yield piece

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        before = self.steps
        super()._send(action, frame, publish)
        question, new = self._question_times, [s for name, s in self.steps.items() if name not in before]
        if question is None or not new or action.draws:
            return
        now = self._now()
        self._question_times = question = replace(question, steps=question.steps + 1)
        came = self.frames.came(frame.number)
        came = now if came is None else came
        beat = Beat(
            new[0].id, new[0].task, action.kind, question.steps, self._on_our_clock(frame, came), came,
            question.asked, now if question.token is None else question.token, now,
        )  # fmt: skip
        self._beats = (*self._beats, beat)[-KEEP:]

    def _note_end(self, step: Step) -> None:
        """The device has answered."""
        self._change_beat(step.id, ended=step.ended, status=step.status)

    def _note_times(self, step: str, times: m.Times | None) -> None:
        """What the device tells about a step, before it is known here how it ended."""
        if times is None or self._offset is None or self._offset[0] != self.epoch:
            return
        away = self._offset[1]
        told = (times.came, times.yes, times.began, times.ended)
        ours = [None if t is None else t / 1000 + away for t in told]
        self._change_beat(step, arrived=ours[0], approved=ours[1], began=ours[2], input_over=ours[3])

    def _note_effects(self) -> None:
        super()._note_effects()
        frame = self.frames.latest
        if frame is None:
            return
        now = self._now()
        taken = self._on_our_clock(frame, now)
        for beat in self._beats:
            if beat.shown is None and beat.ended is not None and beat.step in self._worked:
                self._change_beat(beat.step, shown=max(taken, beat.ended), shown_came=now)

    def _on_our_clock(self, frame: Frame, came: float) -> float:
        offset = came - frame.at / 1000
        known = self._offset
        if known is None or known[0] != self.epoch or offset < known[1]:
            known = self._offset = (self.epoch, offset)
        return frame.at / 1000 + known[1]

    def _change_beat(self, name: str, **new: object) -> None:
        self._beats = tuple(replace(b, **new) if b.step == name else b for b in self._beats)  # type: ignore[arg-type]

    def _end_task(self, how: str) -> None:
        mine = [b for b in self._beats if self.task is not None and b.task == self.task.id]
        if mine:
            log.debug("a request (%s): %s", how, summary(mine))
        super()._end_task(how)


def steps_apart(beats: Sequence[Beat]) -> list[float]:
    """From when one step showed until the input of the next was made, in milliseconds.

    A step of the same answer does not wait until the one before it shows. Then it counts from that one's end.
    """
    done = [b for b in beats if b.status == "done" and b.ended is not None]
    found: list[float] = []
    for last, one in pairwise(done):
        if last.task != one.task or last.ended is None or one.ended is None:
            continue
        began = last.shown if last.shown is not None and last.shown <= one.sent else last.ended
        found.append((one.ended - began) * 1000)
    return found


def summary(beats: Sequence[Beat]) -> str:
    """One line of numbers: how many steps, how they ended, and the middle and the slow end of each part."""
    ended = [b.status for b in beats]
    counts = ", ".join(f"{ended.count(status)} {status}" for status in dict.fromkeys(ended))
    together = sum(b.place > 1 for b in beats)
    parts = {name: [b.spans[name] for b in beats if name in b.spans] for name in _names(beats)}
    figures = {
        "reaction": [b.reaction for b in beats if b.reaction is not None],
        "step to step": steps_apart(beats),
        **parts,
    }
    told = "; ".join(f"{name} {both(times)}" for name, times in figures.items() if times)
    return f"{len(beats)} steps ({counts}), {together} in the answer of the one before; {told}"


def _names(beats: Iterable[Beat]) -> list[str]:
    return list(dict.fromkeys(name for b in beats for name in b.spans))


def both(times: Sequence[float]) -> str:
    """The middle, and what 95 of 100 stay under."""
    slow = sorted(times)[min(len(times) - 1, int(0.95 * len(times)))]
    return f"{statistics.median(times):.0f}/{slow:.0f} ms"
