"""Tells the device how a request goes, and answers each of its numbers in time. See the contract."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

from .. import messages as m
from ..asks import Asks
from ..guiding import Mode
from ..runtime import Publish
from .desk import Desk
from .request import Request

Message = dict[str, object]
CLOSING = frozenset({"done", "failed"})


def short_title(text: str) -> str:
    """A short title for the bar."""
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:59].rstrip() + "…"


class Teller:
    """Sends ``maximus.task`` and ``maximus.say``."""

    def __init__(self, desk: Desk) -> None:
        self._desk = desk
        self.asks = Asks()
        self._repeat_timer: asyncio.TimerHandle | None = None
        self._answer_timer: asyncio.TimerHandle | None = None
        self._answer_by: float | None = None
        self._news = 0.0  # when the device was told something new last
        self._end: tuple[Message, Message | None] | None = None  # the last end, and its reply
        self._reply: Message | None = None
        self.closes: Callable[[], None] = lambda: None  #: What else ends with a request.

    # ---- the request -----------------------------------------------------------------------------

    def tell(self, state: m.TaskState | None = None, *, publish: Publish | None = None) -> None:
        """How the request stands now. The first time, it gets its title."""
        desk, request = self._desk, self._desk.request
        if request is None:
            return
        new = state or ("working" if request.state == "listening" else request.state)
        title = request.title or short_title(request.goal or request.text)
        desk.request = request = replace(request, state=new, title=title, announced=True)
        self._news = desk.now()
        self._send(request, publish)

    def _send(self, request: Request, publish: Publish | None = None) -> None:
        closes = request.state in CLOSING
        ask = self.asks.closing if closes else self.asks.current
        if ask is None:
            self.asks.accept(one.name for one in request.sentences)
            ask = self.asks.closing if closes else self.asks.current
        mode = None if request.mode is Mode.DO else request.mode.value
        message = m.task_message(
            self._desk.epoch, request.id, request.rev, request.state, request.title, ask, mode=mode
        )
        (publish or self._desk.runtime.publish)(m.TASK, message)
        self.asks.sent(ask)
        self.asks.told()
        if closes:
            self.asks.ended(ask)
            self._end, self._reply = (message, self._reply), None
        self._repeat_in(None if closes else self._desk.options.repeat)

    def say(self, text: str, *, publish: Publish | None = None) -> None:
        """Shows a reply. The device shows it only for a request that it knows."""
        request = self._desk.request
        if request is None or not text:
            return
        if not request.announced:
            self.tell("working", publish=publish)
        message = m.say_message(self._desk.epoch, request.id, m.Reply(text))
        self._reply = message
        self._desk.talked("Maximus", text)
        (publish or self._desk.runtime.publish)(m.SAY, message)

    def end(self, state: m.TaskState) -> None:
        """The request is over: ``done`` or ``failed``."""
        self.tell(state)
        self._desk.request = None
        self.closes()
        self.tend()

    def drop(self) -> None:
        """Nobody wants the request any more. Nothing is shown for it."""
        desk, request = self._desk, self._desk.request
        if request is not None and request.announced:
            self._reply = None
            self._send(replace(request, title="", state="failed"))
        elif request is not None:
            for one in request.sentences:
                self.asks.leave_out(one.name)
        desk.request = None
        self.closes()
        self.tend()

    def forget(self) -> None:
        """The device closed everything itself, as after Stop. It expects no answer."""
        self.asks.close()
        self._repeat_in(None)
        self._answer_in(None)
        self._answer_by = self._end = self._reply = None

    def forget_end(self) -> None:
        """What the last request was about is not said again."""
        self._end = self._reply = None

    # ---- numbers ---------------------------------------------------------------------------------

    def listening(self) -> None:
        """Says at once that a new number was heard. That claims nothing yet."""
        since = self._desk.now() - self._patience
        while (number := self.asks.unexplained(since) or self.asks.unnoticed) is not None:
            request = self._desk.request
            title = request.title if request is not None and request.announced else ""
            name, rev = (request.id, request.rev) if request is not None else (self._desk.ids.task(), 1)
            message = m.task_message(self._desk.epoch, name, rev, "listening", title, number)
            self._desk.runtime.publish(m.TASK, message)
            self.asks.noticed(number)
            if self._repeat_timer is None:
                self._repeat_in(self._desk.options.repeat)

    @property
    def _patience(self) -> float:
        options = self._desk.options
        busy = self._desk.request is not None
        return options.no_words if busy else max(options.no_words, options.no_words_alone)

    def tend(self) -> None:
        """Answers what was heard to its end, or sets a time by which to do so."""
        now, options = self._desk.now(), self._desk.options
        self.asks.expire(now, self._patience, options.say_again)
        self._ignore(*self.asks.not_ours)
        if self.asks.due and self._desk.request is None:
            self._ignore(*self.asks.unanswered)
        if self.asks.due and not self.asks.undecided:
            self.tell()
        if self.asks.due:
            self._answer_by = self._answer_by or now + options.answer
            self._answer_in(self._answer_by - now)
            return
        self._answer_by = None
        silent = self.asks.next_noise(self._patience, options.say_again)
        self._answer_in(silent - now + 0.01 if silent is not None else None)

    def _answer_late(self) -> None:
        """The model has not said yet whether the words were for us, and the device waits no longer."""
        self._answer_timer = None
        request = self._desk.request
        if self.asks.due and request is not None and self._answer_by is not None:
            self.asks.accept(one.name for one in request.sentences)
            self.tell()
        self.tend()

    def _ignore(self, *numbers: int) -> None:
        for number in numbers:
            message = m.task_message(self._desk.epoch, self._desk.ids.task(), 1, "ignored", "", number)
            self._desk.runtime.publish(m.TASK, message)
            self.asks.ignored(number)

    def back(self) -> None:
        """The connection is back. What was said last may have been lost with it."""
        request = self._desk.request
        if request is not None and request.announced:
            self.tell()
        elif request is None and self._end is not None:
            message, reply = self._end
            if reply is not None:
                self._desk.runtime.publish(m.TASK, {**message, "state": "working"})
                self._desk.runtime.publish(m.SAY, reply)
            self._desk.runtime.publish(m.TASK, message)
        self.asks.ignored_again()
        self._ignore(*self.asks.missed)
        self.asks.notice_again()
        self.tend()
        self.listening()

    # ---- signs of life ---------------------------------------------------------------------------

    def rest(self) -> None:
        """No connection, so nothing is said."""
        self._repeat_in(None)
        self._answer_in(None)

    def _repeat_in(self, delay: float | None) -> None:
        if self._repeat_timer is not None:
            self._repeat_timer.cancel()
        loop = asyncio.get_running_loop()
        self._repeat_timer = None if delay is None else loop.call_later(delay, self._repeat)

    def _answer_in(self, delay: float | None) -> None:
        if self._answer_timer is not None:
            self._answer_timer.cancel()
        loop = asyncio.get_running_loop()
        self._answer_timer = None if delay is None else loop.call_later(max(0.01, delay), self._answer_late)

    def _repeat(self) -> None:
        """The server is still there. A question that nobody answers does not stay open for ever."""
        self._repeat_timer = None
        request = self._desk.request
        if request is None or not request.announced:
            self.asks.notice_again()
            self.listening()
        elif request.state == "asking" and self._desk.now() - self._news >= self._desk.options.away - 0.01:
            self._desk.keep_goal()
            self.drop()
        else:
            self._send(request)
