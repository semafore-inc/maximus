"""Runs a session on plain asyncio tasks, without a network. For tests and the model comparison."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from ..session import LiveSession
from ..thin.session import ThinSession

Listener = Callable[[str, dict[str, Any]], None]


def _cancel(tasks: list[asyncio.Task[None]]) -> None:
    for task in tasks:
        task.cancel()


class DirectRuntime:
    """Does what semafore-sdk does for a session: cancels old work and refuses what it still sends."""

    def __init__(self, listener: Listener, late: float = 0.0) -> None:
        """With ``late``, old work goes on for so many seconds, as it can on a real runtime."""
        self.late = late
        self._listener = listener
        self._intent = 0
        self._tasks: dict[asyncio.Task[None], bool] = {}
        self.session: LiveSession | ThinSession | None = None
        self.failures: list[BaseException] = []

    def publish(self, topic: str, data: dict[str, Any]) -> None:
        """Hands an event to the device at once."""
        self._listener(topic, data)

    def replace_intent(self, intent: dict[str, Any]) -> None:
        """Cancels whatever was started for the old request."""
        self._intent += 1
        old = [task for task, fenced in self._tasks.items() if fenced]
        if self.late:
            asyncio.get_running_loop().call_later(self.late, _cancel, old)
        else:
            _cancel(old)

    def start_work(self, turn: int) -> None:
        """See :class:`~maximus_server.session.Runtime`."""
        self._spawn(self._get().work(turn, self._fenced()))

    def start_check(self, turn: int) -> None:
        """See :class:`~maximus_server.session.Runtime`."""
        self._spawn(self._get().check(turn, self._fenced()))

    def start_tidy(self) -> None:
        """See :class:`~maximus_server.session.Runtime`."""
        self._spawn(self._get().tidy(), fenced=False)

    def close(self) -> None:
        """Cancels everything."""
        for task in list(self._tasks):
            task.cancel()

    def _get(self) -> LiveSession | ThinSession:
        if self.session is None:
            raise RuntimeError("connect a session first")
        return self.session

    def _fenced(self) -> Listener:
        intent = self._intent

        def publish(topic: str, data: dict[str, Any]) -> None:
            if intent == self._intent:
                self.publish(topic, data)

        return publish

    def _spawn(self, work: Coroutine[Any, Any, None], *, fenced: bool = True) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks[task] = fenced
        task.add_done_callback(self._ended)

    def _ended(self, task: asyncio.Task[None]) -> None:
        self._tasks.pop(task, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            self.failures.append(error)
