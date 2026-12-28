"""Takes the waits of each request of a session, see :mod:`~maximus_server.waits`.

It only looks on. Every moment of a request goes to one cause, the first of these that holds:

- ``device``: a step is out and the model is not asked.
- ``sentence``: a step is written and waits for the end of the sentence.
- ``picture``: the last step is done, no picture shows it yet, and the model is not asked.
- ``look``, ``repeat``: a step was held until the model has seen a newer picture, or because it was written
  again before the first one showed. That lasts until the next step is sent, with the questions in between.
- ``model``: the model is asked and has not written a line. ``answer``: it is writing the rest.
- ``sentence`` again: the person is still speaking, and nothing else is going on.
- ``check``: the checker looks at what was done.
- ``other``: pauses of the server itself.

So an answer that comes fast but for a picture from before the last step gains nothing: the wait for the
next step starts at the picture that shows the last one, and what was asked in vain before it counts too.

The clock for words is the server's, and starts when the last word arrived that changed the text. The news
that a sentence is over changes no text, so waiting for it is a part of the wait. The time that the recogniser
took before a word arrived is not in these numbers.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field, replace

from . import messages as m
from .models import End
from .rules import plain
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .unsettled import Carrying
from .waits import Timeline, Wait, Waited, summary, told, told_one

log = logging.getLogger("maximus.waits")

KEEP = 200  #: Requests of one session for :meth:`Waiting.waits`.


@dataclass(frozen=True)
class _Open:
    """The request that is being timed."""

    task: str
    held: tuple[int, int]  #: How often a step had been held for a look and as a repeat, at the last mark.
    line: Timeline = field(default_factory=Timeline)
    steps: int = 0
    first: str | None = None  #: The first input step.
    words: float = 0.0  #: The last word before it.
    first_sent: Wait | None = None
    first_done: Wait | None = None
    later: tuple[Wait, ...] = ()
    last: str | None = None  #: The newest input step.
    shown: float | None = None  #: When a picture first showed what that one did.
    shown_by: int = 0  #: The number of that picture. A step from an older one did not wait for it.
    hold: str = ""  #: ``look`` or ``repeat``, until the next step is sent.
    last_done: float | None = None  #: When the device said that the newest step was done.
    #: A number for the text of each utterance, never the text.
    said: frozenset[tuple[str, int]] = frozenset()
    spoke: float = 0.0  #: When that last got a new word.
    after_done: tuple[Wait, ...] = ()


class Waiting(Carrying):
    """Looks on, and changes nothing of what the session does."""

    waited: tuple[Waited, ...] = ()  #: The requests of this session that are over, the newest last.
    _timing: _Open | None = None
    _model_writes = ""  #: ``model`` or ``answer`` while it is asked for a step, else empty.

    def waits(self) -> str:
        """The middle and the slow end of this session, with a request that is still open."""
        self._tell_waits("left open")
        return told(summary(self.waited))

    # ---- the moments ---------------------------------------------------------------------------

    def picture(self, frame: Frame, *, arrival: int | None = None) -> None:
        super().picture(frame, arrival=arrival)
        self._mark()

    def result(self, result: m.Result) -> None:
        super().result(result)
        self._mark()
        timing, step, now = self._timing, self.steps.get(result.id), self._now()
        if timing is None or step is None or step.status != "done":
            return
        if step.id == timing.last and timing.last_done is None:
            self._timing = timing = replace(timing, last_done=now)
        if step.id == timing.first and timing.first_done is None:
            done = Wait((now - timing.words) * 1000, timing.line.split(timing.words, now))
            self._timing = replace(timing, first_done=done)

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        before = self.counters["actions"]
        self._mark()
        super()._send(action, frame, publish)
        timing = self._timing
        if timing is None or action.draws or self.counters["actions"] == before:
            return
        now, name, words = self._now(), next(reversed(self.steps)), timing.spoke
        if timing.steps == 0:
            sent = Wait((now - words) * 1000, timing.line.split(words, now))
            timing = replace(timing, first=name, words=words, first_sent=sent)
        elif timing.shown is not None and frame.number >= timing.shown_by:
            since = max(timing.shown, words)
            wait = Wait((now - since) * 1000, timing.line.split(since, now))
            done = max(timing.last_done or timing.shown, words)
            after = Wait((now - done) * 1000, timing.line.split(done, now))
            timing = replace(timing, later=(*timing.later, wait), after_done=(*timing.after_done, after))
        self._timing = replace(timing, steps=timing.steps + 1, last=name, shown=None, hold="", last_done=None)
        self._mark()

    async def _pieces(self) -> AsyncGenerator[str | End, None]:
        counts = self._look is None and self.task is not None
        if counts:
            self._model_writes = "model"
            self._mark()
        try:
            async with aclosing(super()._pieces()) as pieces:
                async for piece in pieces:
                    yield piece
        finally:
            if counts:
                self._model_writes = ""
                self._mark()

    def _read(self, raw: str, turn: Turn, publish: Publish) -> None:
        super()._read(raw, turn, publish)
        if self._model_writes == "model":
            self._model_writes = "answer"
        self._mark()

    def _release(self) -> None:
        super()._release()
        self._mark()

    def _maybe_check(self) -> None:
        super()._maybe_check()
        self._mark()

    async def check(self, turn: int, publish: Publish) -> None:
        self._mark()
        try:
            await super().check(turn, publish)
        finally:
            self._mark()

    def _end_task(self, how: str) -> None:
        self._tell_waits(how)
        super()._end_task(how)

    def _start_clean(self) -> None:
        self._tell_waits("given up")  # nothing is left to tell if it has ended in another way
        super()._start_clean()

    # ---- what it waits for ---------------------------------------------------------------------

    def _mark(self) -> None:
        """Notes what the request waits for from now on. A request is timed from its first mark."""
        try:
            self._note()
        except Exception as error:  # the times are not worth a request. Its text could hold what was said
            self._timing = None
            log.warning("the waits of a request were not taken: %s", type(error).__name__)

    def _note(self) -> None:
        task = self.task
        if task is None:
            return
        held = (self.counters["looked_first"], self.counters["blocked_repeat"])
        timing = self._timing
        if timing is None or timing.task != task.id:
            self._tell_waits("broken off")
            timing = _Open(task.id, held, spoke=self._now())
        if held[0] > timing.held[0]:
            timing = replace(timing, hold="look")
        elif held[1] > timing.held[1]:
            timing = replace(timing, hold="repeat")
        now, last = self._now(), self.steps.get(timing.last or "")
        said = frozenset((name, hash(plain(self._transcript.text(name)))) for name in task.utterances)
        if not said <= timing.said:
            timing = replace(timing, spoke=now)
        timing = replace(timing, said=said)
        newest = self.frames.latest
        if timing.shown is None and last is not None and last.status == "done" and self._shows(last):
            timing = replace(timing, shown=now, shown_by=newest.number if newest is not None else 0)
        self._timing = timing = replace(timing, held=held)
        self._timing = replace(timing, line=timing.line.mark(now, self._cause(timing)))

    def _cause(self, timing: _Open) -> str:
        """See the module text."""
        asked = self._model_writes
        if not asked and any(self._runs(step) for step in self._mine()):
            return "device"
        if self._gate.queue:
            return "sentence"
        last = self.steps.get(timing.last or "")
        unseen = last is not None and last.status == "done" and timing.shown is None
        if not asked and (unseen or not self._has_current_picture()):
            return "picture"
        if timing.hold or asked:
            return timing.hold or asked
        if self._speaking and not self._checking:
            return "sentence"
        return "check" if self._checking else "other"

    def _tell_waits(self, how: str) -> None:
        timing, self._timing = self._timing, None
        if timing is None:
            return
        now, words = self._now(), timing.spoke
        total = Wait((now - words) * 1000, timing.line.split(words, now))
        waited = Waited(
            how, timing.steps, timing.first_sent, timing.first_done, timing.later, total, timing.after_done
        )
        self.waited = (*self.waited, waited)[-KEEP:]
        log.info("a request (%s) waited: %s", how, told_one(waited))
