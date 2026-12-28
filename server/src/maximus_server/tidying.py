"""Keeps questions short: takes older pictures away, and after many answers begins the conversation anew.

Both are done at a few chosen points. In between, each question goes on from the last one byte by byte, so
that a model server that has read that one reads only what is new.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace

from .conversation import Conversation, Part
from .models import ModelError
from .pieces import Piece, changed, in_pieces, whole_in
from .seeing import Frame
from .serious import Serious
from .shorten import shorter
from .tasks import Step
from .trimming import accounts_of, pictures_in, pointed_in, without

log = logging.getLogger("maximus.session")

#: How many pictures one question may add.
ROOM = 4


class Tidier(Serious):
    """The part of a session that keeps the conversation with the model short."""

    #: A request, and the number of messages that there were before its first question.
    _asked_from: tuple[str, int] = ("", 0)
    _start_over: str  #: See :class:`~maximus_server.work.Worker`.

    def _read_already(self) -> Frame | None:
        """The newest picture as it was read. :class:`~maximus_server.reading.Reader` knows it."""
        raise NotImplementedError

    def _make_short(self) -> None:
        """Before each question. Mostly there is nothing to do."""
        task = self.task
        if task is not None and self._asked_from[0] != task.id:
            self._asked_from = (task.id, len(self.conversation.messages))
        if self._is_too_long() or self._start_over:
            latest = self._picture_to_keep()
            self.conversation = self._shorter(self._still_meant())
            self._begins_anew(latest)
        elif self.options.keep_words:
            self._take_pictures_away()

    def _begins_anew(self, latest: Frame | None) -> None:
        self._asked_from = (self._asked_from[0], 1)
        self._briefing.restart(latest)
        self._know_only(set(pictures_in(self.conversation)))

    def _take_pictures_away(self) -> None:
        """All that nothing refers to, once there are too many of them."""
        options, talk = self.options, self.conversation
        most = options.max_pictures - ROOM if options.read_ahead else options.keep_pictures
        if talk.pictures <= most:
            return
        keep = self._with_wholes(self._referred_to() | self._shown_now() | self._compared_with())
        held = set(pictures_in(talk))
        if len(held - keep) <= most:
            return
        self.conversation = without(talk, keep)
        self._know_only(held & keep)
        self.counters["trimmed"] += 1

    def _with_wholes(self, numbers: set[int]) -> set[int]:
        """These pictures, and the whole ones of which some of them are parts."""
        held = pictures_in(self.conversation)
        return numbers | {p.of for n in numbers if isinstance(p := held.get(n), Piece)}

    def _whole_shown(self) -> Frame | None:
        """The newest whole picture that the model has, if it is still known what has changed since."""
        number = whole_in(self.conversation)
        return None if number is None else self.frames.get(number)

    def _compared_with(self) -> set[int]:
        """The whole picture next to which only a part of the newest one will be shown."""
        latest, whole = self.frames.latest, self._whole_shown()
        if latest is None or whole is None or not changed(latest, whole, self.options.changed_part):
            return set()
        return {whole.number}

    def _as_shown(self, parts: Sequence[Part]) -> tuple[Part, ...]:
        """The next message as it is sent: perhaps only the part of the newest picture that changed."""
        latest = self.frames.latest
        if latest is None or not self.options.changed_part or self._read_already() is not None:
            return tuple(parts)
        return in_pieces(parts, latest, self._whole_shown(), self.options.changed_part)

    def _know_only(self, numbers: set[int]) -> None:
        """The model sees only these pictures now. One that it needs again is shown again."""
        mark = self._briefing.mark()
        self._briefing.back_to(
            replace(mark, pictures=frozenset(numbers), named=mark.named & numbers, notes=())
        )

    def _shown_now(self) -> set[int]:
        """The picture that shows the screen as it is, if the model has it already."""
        mark = self._briefing.mark()
        return {mark.shown_as} if mark.shown_as is not None and mark.latest is self.frames.latest else set()

    def _referred_to(self) -> set[int]:
        """What the person pointed at in this request. Then what waits for its effect, or to be sent."""
        steps = [s.frame for s in self._mine() if not s.action.draws and self._awaits_effect(s)]
        waiting = [frame.number for _, frame in self._gate.queue if frame is not None]
        planned = sorted({*steps, *waiting}, reverse=True)
        meant = (*sorted(self._pointed(), reverse=True), *planned)
        return set(list(dict.fromkeys(meant))[: self.options.referred_pictures])

    def _awaits_effect(self, step: Step) -> bool:
        """Whether nobody can know yet what this step did."""
        doubtful = step.status == "unknown" and step.verdict is None
        return self._runs(step) or doubtful or (step.status == "done" and not self._shows(step))

    def _pointed(self) -> Mapping[int, tuple[str, ...]]:
        if self.task is None or self.task.id != self._asked_from[0]:
            return {}
        return pointed_in(self.conversation.messages[self._asked_from[1] :])

    def _still_meant(self) -> tuple[Part, ...]:
        """The pictures that words of this request are about, for a conversation without those words."""
        if not self.options.keep_words:
            return ()
        pointed, stay = self._pointed(), self._referred_to()
        latest = self._picture_to_keep()
        last = {latest.number} if latest is not None else set()  # it comes after them in any case
        held = pictures_in(self.conversation)
        shown = {
            n: p for n, p in held.items() if n in (stay & pointed.keys()) - last and not isinstance(p, Piece)
        }
        pictures = (part for n, p in shown.items() for part in (f"picture {n}:", p))
        gone = accounts_of(self.conversation, sorted(pointed.keys() - shown.keys() - last))
        return (*gone, *pictures, *(line for lines in pointed.values() for line in lines))

    def _is_too_long(self) -> bool:
        """Whether the next question needs a shorter conversation, although the model has to read it anew."""
        talk, options = self.conversation, self.options
        if options.keep_words:
            asked = sum(message.role == "user" for message in talk.messages)
            tokens = options.shorten_now if options.read_ahead else options.shorten_at
            return asked >= options.keep_answers or talk.tokens > tokens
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
            shorter = self._shorter(self._still_meant())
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
                self._begins_anew(latest)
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
        self._begins_anew(self._picture_to_keep())
        for step in self._doubtful():
            self._briefing.note(f"{step.short} may have run. Do not repeat it before you have looked")

    def _shorter(self, meant: Sequence[Part] = ()) -> Conversation:
        short = shorter(
            self.log,
            self._request(),
            self._picture_to_keep(),
            self._prompt,
            speaking=self._speaking,
            step=self.options.history_step,
            meant=meant,
        )
        if self.task is not None and self.task.plan is not None:
            short = short.add("user", self.task.plan.summary())
        return self.conversation.with_messages(short.messages)

    def _picture_to_keep(self) -> Frame | None:
        """The picture that a shorter conversation holds."""
        return self.frames.latest
