"""What each answer of the model was, for the log: its kind, what set it off, and what the model could see.

Most of the time of a request goes into answers. Those that lead to no step can only be made fewer if the
log says which they were. Only times and words from this file are written, and nothing that was said or shown.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass

from .models import End
from .runtime import Publish
from .speed import Timed
from .state import Turn

log = logging.getLogger("maximus.answers")

#: Last lines that say by themselves what kind of answer it was.
ENDS = frozenset({"wait", "done", "ask", "fail"})
#: Of these, a look at the screen has many while the server only watches it. They are not told.
QUIET = frozenset({"wait", "nothing", "broken off"})


@dataclass(frozen=True)
class _Asked:
    """What was so when the model was asked."""

    at: float
    why: str
    screen: str
    person: str
    look: bool  #: Whether the server only watches the screen.


def kind_of(turn: Turn) -> str:
    """One word or two for an answer. A step that was sent, or waits to be, counts more than the rest."""
    if turn.ended == "change":  # it ends the answer at once, before all of it has come
        return "change"
    if not turn.complete:
        return "broken off"
    if turn.wrote or turn.again:
        return "step"
    if turn.ignored:
        return "not for us"
    if turn.inputs or turn.blocked or turn.held or turn.late or turn.twice:
        return "not sent"
    if turn.ended in ENDS:
        return turn.ended
    if turn.shown:
        return "shown"
    if turn.dropped:
        return "not readable"
    return "note" if turn.noted else "nothing"


class Told(Timed):
    """Writes one line for each answer, but none for a look at the screen that nothing came of."""

    _question_was: _Asked | None = None
    _set_off = ""
    _went_on = False  # the words that the model wanted to ignore had gone on meanwhile

    async def _ask(self, turn: int, publish: Publish) -> None:
        task = self.task
        if task is not None and self._briefing.has_new_text(self._transcript, task.utterances):
            self._set_off = "new words"
        else:
            self._set_off = "a new picture" if self.frames.seen > self._asked_with else "nothing new"
        await super()._ask(turn, publish)

    async def _pieces(self) -> AsyncGenerator[str | End, None]:
        self._went_on = False
        if self.task is not None:
            person, look = "spoke" if self._speaking else "was quiet", self._look is not None
            self._question_was = _Asked(self._now(), self._set_off, self._what_shows(), person, look)
        async with aclosing(super()._pieces()) as pieces:
            async for piece in pieces:
                yield piece

    def _what_shows(self) -> str:
        """How far the last step was when the model was asked."""
        mine = [s for s in self._mine() if not s.action.draws]
        if not mine:
            return "no step yet"
        if any(map(self._runs, mine)):
            return "a step still ran"
        last = max(mine, key=lambda s: s.ended)
        if last.status == "unknown":
            return "the last step may have run"
        if last.status != "done":
            return "the last step did not run"
        return "the last step showed" if self._shows_effect(last) else "a step did not show yet"

    def _ignore(self) -> bool:
        early = self.counters["ignored_early"]
        ignored = super()._ignore()
        self._went_on = self.counters["ignored_early"] > early
        return ignored

    def _close_turn(self) -> None:
        turn, asked, self._question_was = self._turn, self._question_was, None
        super()._close_turn()
        if turn is None or asked is None:
            return
        kind = kind_of(turn)
        if kind == "not for us" and self._went_on:
            kind = "ignored too early"
        if asked.look and kind in QUIET:
            return
        log.info(
            "an answer (%s) after %.0f ms, %s, %s, the person %s",
            kind, (self._now() - asked.at) * 1000, asked.why, asked.screen, asked.person,
        )  # fmt: skip
