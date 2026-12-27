"""A shorter conversation, made of the log of what happened and the newest picture."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace

from .conversation import Conversation
from .models import ModelError
from .seeing import Frame
from .serious import Serious
from .shorten import shorter

log = logging.getLogger("maximus.session")

#: How many pictures one question may add.
ROOM = 4


class Tidier(Serious):
    """The part of a session that keeps the conversation with the model short."""

    def _is_too_long(self) -> bool:
        """Whether the next question needs a shorter conversation, although the model has to read it anew."""
        talk, options = self.conversation, self.options
        # One that is prepared in a quiet moment is read for nothing if something changes meanwhile.
        if options.read_ahead:
            return talk.tokens > options.shorten_now or talk.pictures > options.max_pictures - ROOM
        # Each question takes time and money for everything before it, even if the model has read it before.
        return talk.tokens > options.shorten_at or talk.pictures > options.keep_pictures

    def _maybe_tidy(self) -> None:
        options = self.options
        if not options.read_ahead or self._tidying:
            return  # the next question begins a shorter one, if that is needed
        if self.conversation.tokens > options.shorten_at:
            self._tidying = True
            self.runtime.start_tidy()

    async def tidy(self) -> None:
        """In a quiet moment, prepares a shorter conversation and lets the model server read it."""
        try:
            while self._turn is not None or self._now() - self._last_words < self.options.idle:  # noqa: ASYNC110
                await asyncio.sleep(self.options.idle / 3)  # quiet is a time, not an event
            old, latest = self.conversation, self._picture_to_keep()
            shorter = self._shorter()
            try:
                await self._model.warm(shorter)
            except ModelError as error:
                log.warning("tidy: %s", error)
                return
            except Exception as error:
                log.warning("tidy: the model client broke: %s", type(error).__name__)
                return
            if self.conversation is old and self._turn is None:
                self.conversation = shorter
                self.counters["shortened"] += 1
                self._briefing.restart(latest)
        finally:
            self._tidying = False

    def _unlearn(self, utterance: str) -> None:
        """Takes a sentence that nobody finished out of what the model knows, and what it made of it.

        A line that asks the model to do nothing because of it would not be enough. Steps that wait may come
        from it too, so the model has to write them again.
        """
        self._drop_queue()
        self._question, self._said = "", ()
        if self.task is not None and not self.task.named:
            self.task = replace(self.task, title="")  # made of those words. The next one is made of the rest
        self.log.take_out(utterance)
        self._briefing.forget_notes()
        self._briefing.forget_utterance(utterance)
        self.conversation = self._shorter()
        self._briefing.restart(self._picture_to_keep())
        for step in self._doubtful():
            self._briefing.note(f"{step.short} may have run. Do not repeat it before you have looked")

    def _shorter(self) -> Conversation:
        return shorter(
            self.log, self._request(), self._picture_to_keep(), self._prompt, speaking=self._speaking
        )

    def _picture_to_keep(self) -> Frame | None:
        """The picture that a shorter conversation holds."""
        return self.frames.latest
