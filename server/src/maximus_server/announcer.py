"""Tells the device what is being worked on, and answers every numbered request in time."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from . import messages as m
from .asks import Asks
from .hearing import Transcript
from .runtime import Options, Publish, Runtime
from .tasks import Task, TaskLog

#: States that close a request on the device.
CLOSING = frozenset({"done", "failed", "ignored"})


class Announcer:
    """The part of a session that sends ``maximus.task`` and ``maximus.say``."""

    def __init__(self, runtime: Runtime, options: Options | None, epoch: int) -> None:
        self.runtime = runtime
        self.options = options or Options()
        self.epoch = epoch
        self.task: Task | None = None
        self.log = TaskLog()
        self._ids = m.Ids()
        self._transcript = Transcript()
        self._asks = Asks()
        self._answer_timer: asyncio.TimerHandle | None = None
        self._answer_by: float | None = None
        self._repeat_timer: asyncio.TimerHandle | None = None
        #: How the last request ended, and when. The message may have been lost with the connection.
        self._ended: tuple[Task, m.Reply | None, float] | None = None
        self._reply: m.Reply | None = None  # the last one for the current request
        self._news = 0.0  # when the device was last told something that it did not know

    def _now(self) -> float:
        return asyncio.get_running_loop().time()

    def _request(self) -> str:
        """Everything the person said about the current request."""
        if self.task is None:
            return ""
        heard = (self._transcript.get(name) for name in self.task.utterances)
        return ". ".join(u.text for u in heard if u is not None and not u.aside)

    def _announce(self, publish: Publish | None = None, state: m.TaskState | None = None) -> None:
        if self.task is None:
            return
        if not self.task.announced and not self.task.named and state != "ignored":
            self.task = replace(self.task, title=short_title(self._request()))
        self.task = replace(self.task, announced=True, state=state or self.task.state)
        self._news = self._now()
        self._send_task(self.task, publish or self.runtime.publish)

    def _send_task(self, task: Task, publish: Publish) -> None:
        closes = task.state in CLOSING
        ask = self._asks.heard if closes else self._asks.current
        publish(m.TASK, m.task_message(self.epoch, task.id, task.rev, task.state, task.title, ask))
        self._ended = (task, self._reply, self._now()) if closes else None
        self._reply = None if closes else self._reply
        if task.state != "listening":  # which the device does not take for an answer
            self._asks.told()
        self._set_repeat_timer(None if closes else self.options.repeat)

    def _set_repeat_timer(self, delay: float | None) -> None:
        if self._repeat_timer is not None:
            self._repeat_timer.cancel()
        loop = asyncio.get_running_loop()
        self._repeat_timer = None if delay is None else loop.call_later(delay, self._repeat)

    def _repeat(self) -> None:
        """Tells the device that the server is still there.

        Not for ever while it is the person's turn: the screen is sent for as long as a request is open.
        """
        self._repeat_timer = None
        task = self.task
        if task is None or not task.announced:
            return
        if task.state == "working" or self._now() - self._news < self.options.away:
            self._send_task(task, self.runtime.publish)

    def _stop_timers(self) -> None:
        self._answer_by = None
        self._set_repeat_timer(None)
        self._set_answer_timer(None)

    def _say(self, reply: m.Reply, publish: Publish) -> None:
        if self.task is not None and reply.shown:
            self.log.add("said", self.task.id, self.task.rev, shown=reply.shown, spoken=reply.spoken)
            publish(m.SAY, m.say_message(self.epoch, self.task.id, reply))
            self._reply = reply

    def _repeat_end(self) -> None:
        """Says again how the last request ended. The device ignores it if it has heard it before."""
        if self._ended is None:
            return
        task, reply, at = self._ended
        if reply is not None and reply.shown and self._now() - at < self.options.reply_again:
            self.runtime.publish(m.SAY, m.say_message(self.epoch, task.id, reply))
        self._send_task(task, self.runtime.publish)
        self._ended = (task, reply, at)

    def _answer_asks(self) -> None:
        """Answers what was heard to its end, or sets a time by which to do so."""
        now = self._now()
        self._asks.expire(now - self.options.no_words)
        if self._asks.due:
            if self.task is None:
                self._send_task(Task(self._ids.task(), "", now, state="ignored"), self.runtime.publish)
            elif self.task.announced:
                self._answer()
            else:
                # The model may still find that this was not for us, so the words are not shown yet.
                # More speech must not put the answer off.
                self._answer_by = self._answer_by or now + self.options.answer
                self._set_answer_timer(self._answer_by - now)
                return
        self._answer_by = None
        silent = self._asks.oldest_silent()
        self._set_answer_timer(None if silent is None else silent + self.options.no_words - now + 0.01)

    def _answer(self) -> None:
        listening = self.task is not None and self.task.state == "listening"
        self._announce(state="working" if listening else None)

    def _set_answer_timer(self, delay: float | None) -> None:
        if self._answer_timer is not None:
            self._answer_timer.cancel()
        loop = asyncio.get_running_loop()
        self._answer_timer = None if delay is None else loop.call_later(max(0.01, delay), self._answer_late)

    def _answer_late(self) -> None:
        self._answer_timer = None
        if self._asks.due and self.task is not None:
            self._answer()
        self._answer_asks()


def short_title(text: str) -> str:
    """A short title for the bar."""
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:59].rstrip() + "…"
