"""Tells the device what is being worked on, and answers every numbered request in time."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from . import messages as m
from .asks import Asks
from .hearing import Transcript
from .runtime import Options, Publish, Runtime
from .tasks import Task, TaskLog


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
        self._send_task(self.task, publish or self.runtime.publish)

    def _send_task(self, task: Task, publish: Publish) -> None:
        publish(
            m.TASK, m.task_message(self.epoch, task.id, task.rev, task.state, task.title, self._asks.heard)
        )
        self._asks.told()

    def _say(self, reply: m.Reply, publish: Publish) -> None:
        if self.task is not None and reply.shown:
            self.log.add("said", self.task.id, self.task.rev, shown=reply.shown, spoken=reply.spoken)
            publish(m.SAY, m.say_message(self.epoch, self.task.id, reply))

    def _answer_asks(self) -> None:
        """Answers what was heard to its end, or sets a time by which to do so."""
        now = self._now()
        self._asks.expire(now - self.options.no_words)
        if self._asks.due:
            if self.task is None:
                self._send_task(Task(self._ids.task(), "", now, state="ignored"), self.runtime.publish)
            elif self.task.announced:
                self._announce()
            else:
                # The model may still find that this was not for us, so the words are not shown yet.
                self._set_answer_timer(self.options.answer)
                return
        silent = self._asks.oldest_silent()
        self._set_answer_timer(None if silent is None else silent + self.options.no_words - now + 0.01)

    def _set_answer_timer(self, delay: float | None) -> None:
        if self._answer_timer is not None:
            self._answer_timer.cancel()
        loop = asyncio.get_running_loop()
        self._answer_timer = None if delay is None else loop.call_later(max(0.01, delay), self._answer_late)

    def _answer_late(self) -> None:
        self._answer_timer = None
        if self._asks.due and self.task is not None:
            self._announce()
        self._answer_asks()


def short_title(text: str) -> str:
    """A short title for the bar."""
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:59].rstrip() + "…"
