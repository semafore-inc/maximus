"""Lets the model server read the newest picture before anybody has asked for something.

A picture is most of what a question has to read. If it was read before, with the same words in front of it,
only the new words are left. The model server does one thing at a time for each person: nothing is read or
checked while a question is open. ``Options.read_ahead`` switches all of this off.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
from dataclasses import dataclass, replace

from . import messages as m
from .briefing import picture_parts
from .conversation import Conversation
from .feed import Feed
from .seeing import Frame

log = logging.getLogger("maximus.reading")

#: How long to leave a model server alone that failed.
FAILED_S = 20.0


@dataclass(frozen=True)
class _Read:
    """What was read: a picture after a conversation. The picture itself is not kept."""

    number: int
    display: int
    digest: bytes
    after: Conversation

    @classmethod
    def of(cls, frame: Frame, after: Conversation) -> _Read:
        return cls(frame.number, frame.display, hashlib.sha256(frame.data).digest(), after)

    def shows(self, frame: Frame | None, after: Conversation) -> bool:
        """Whether this is the same picture in the same place, perhaps with another number."""
        return (
            frame is not None
            and after is self.after
            and frame.display == self.display
            and hashlib.sha256(frame.data).digest() == self.digest
        )


class Reader(Feed):
    """The part of a session that has pictures read ahead."""

    _known: _Read | None = None
    _reading: asyncio.Task[None] | None = None
    _being_read: _Read | None = None
    _next_read: float = -math.inf
    _read_until: float = -math.inf  # nobody has spoken for a while after this

    @property
    def _questions_first(self) -> bool:
        """In the live view, and for what is asked during a pause."""
        return self._view in (m.LIVE, m.OFF) and self.options.read_ahead

    def _somebody_speaks(self) -> None:
        """The words come in a moment. Until then, there is time to read."""
        self._look_at_pointer()
        self._read_until = self._now() + self.options.read_ahead_for
        self._next_read = min(self._next_read, self._now())
        self._read_ahead()

    def _read_ahead(self) -> None:
        """Has the newest picture read, unless there is something more important to do."""
        now, latest = self._now(), self.frames.latest
        busy = self.task is not None or self._turn is not None or self._tidying or self._reading is not None
        if (
            not (self._is_live and self._questions_first)
            or busy
            or latest is None
            or not self._next_read <= now <= self._read_until
        ):
            return
        if self._known is not None and self._known.shows(latest, self.conversation):
            return
        self._next_read = now + self.options.read_ahead_every
        self._being_read = _Read.of(latest, self.conversation)
        talk = self.conversation.add("user", *picture_parts(latest))
        self._reading = asyncio.create_task(self._have_read(self._being_read, talk))

    async def _have_read(self, what: _Read, talk: Conversation) -> None:
        try:
            async with asyncio.timeout(self.options.check):
                await self._model.warm(talk)
            self._known = what
            self.counters["read_ahead"] += 1
        except Exception as error:
            self._leave_alone(error)
        finally:
            if self._being_read is what:
                self._reading = self._being_read = None

    def _leave_alone(self, error: Exception) -> None:
        """It only costs time. A question would tell the person if the model server is gone."""
        self._next_read = self._now() + FAILED_S
        log.warning("a picture was not read ahead: %s", type(error).__name__)  # its text could hold anything

    def _stop_reading(self) -> None:
        if self._reading is not None:
            self._reading.cancel()
        self._reading = self._being_read = None

    async def _make_room(self) -> bool:
        """Before a question: ends a check, and what is being read. ``True`` if that took time.

        If it is the picture that the question needs, waiting for it is faster than having it read twice.
        """
        if self._questions_first:
            self._put_check_off()
        if self._reading is None:
            return False
        same = self._being_read is not None and self._being_read.shows(self.frames.latest, self.conversation)
        if same:
            await asyncio.wait({self._reading}, timeout=self.options.read_ahead_wait)
        self._stop_reading()
        return same

    def _read_already(self) -> Frame | None:
        """The newest picture as it was read, if it was."""
        latest, read = self.frames.latest, self._known
        if latest is None or read is None or not read.shows(latest, self.conversation):
            return None
        return replace(latest, number=read.number)

    def _check_must_wait(self) -> bool:
        """A step that still runs is followed by the next question, which would only end the check."""
        return self._questions_first and (
            self._turn is not None or any(self._runs(s) for s in self._mine() if not s.action.draws)
        )

    # ---- when to look for something to read ----------------------------------------------------

    def picture(self, frame: Frame, *, arrival: int | None = None) -> None:
        """See :meth:`Feed.picture`."""
        super().picture(frame, arrival=arrival)
        self._read_ahead()

    def _look_at_age(self) -> None:
        super()._look_at_age()
        if not self._is_live:
            self._stop_reading()
        self._read_ahead()

    def _delete_pictures(self) -> None:
        self._stop_reading()
        self._known = None
        super()._delete_pictures()
