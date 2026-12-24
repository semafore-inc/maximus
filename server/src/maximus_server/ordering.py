"""Puts updates back in order.

semafore 0.1.1 starts one handler per update, and updates that arrive close together can reach
handlers in any order. Results and typed text must all arrive, in order. For pictures and the pointer
only the newest one matters.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger("maximus.ordering")


class InOrder:
    """Delivers updates by version, waiting ``patience`` seconds at most for a missing one."""

    def __init__(self, deliver: Callable[[Any], None], *, patience: float = 0.05) -> None:
        self._deliver = deliver
        self._patience = patience
        self._next = 1
        self._waiting: dict[int, Any] = {}
        self._timer: asyncio.TimerHandle | None = None

    def put(self, version: int, value: Any) -> None:
        """Takes one update. Versions start at 1 and rise by 1."""
        if version < self._next:
            return
        self._waiting[version] = value
        self._drain()

    def _drain(self) -> None:
        while self._next in self._waiting:
            value = self._waiting.pop(self._next)
            self._next += 1
            try:
                self._deliver(value)
            except Exception as error:
                # The type only: the message could hold what the person typed.
                log.error("an update could not be handled: %s", type(error).__name__)
        if not self._waiting:
            self._cancel()
        elif self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(self._patience, self._skip)

    def _skip(self) -> None:
        self._timer = None
        if self._waiting:
            self._next = min(self._waiting)
            self._drain()

    def _cancel(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None


class Newest:
    """Tells whether an update is newer than every one before it."""

    def __init__(self) -> None:
        self._seen = 0

    def is_new(self, version: int) -> bool:
        """``False`` for an update that is older than one already seen."""
        if version <= self._seen:
            return False
        self._seen = version
        return True
