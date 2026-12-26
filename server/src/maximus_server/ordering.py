"""Puts updates back in order.

semafore 0.1.1 starts one handler per update, and updates that arrive close together can reach
handlers in any order. Results and typed text must all arrive, in order. For pictures and the pointer
only the newest one matters.

A newer semafore delivers in order by itself, as ``test_ordered_delivery_needs_no_guard_of_ours`` shows.
This module can go once the server no longer supports 0.1.1, except for :class:`AfterHello`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger("maximus.ordering")


class InOrder:
    """Delivers updates by version, waiting ``patience`` seconds at most for a missing one."""

    def __init__(self, deliver: Callable[[Any], None], *, patience: float = 0.05, late: bool = False) -> None:
        """``late`` also delivers an update that comes after ones that followed it."""
        self._deliver = deliver
        self._late = late
        self._missing: set[int] = set()
        self._patience = patience
        self._next = 1
        self._waiting: dict[int, Any] = {}
        self._timer: asyncio.TimerHandle | None = None

    def put(self, version: int, value: Any) -> None:
        """Takes one update. Versions start at 1 and rise by 1."""
        if version < self._next:
            if self._late and version in self._missing:
                self._missing.discard(version)
                self._hand_over(value)
            return
        self._waiting[version] = value
        self._drain()

    def _drain(self) -> None:
        while self._next in self._waiting:
            value = self._waiting.pop(self._next)
            self._next += 1
            self._hand_over(value)
        if not self._waiting:
            self._cancel()
        elif self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(self._patience, self._skip)

    def _hand_over(self, value: Any) -> None:
        try:
            self._deliver(value)
        except Exception as error:
            # The type only: the message could hold what the person typed.
            log.error("an update could not be handled: %s", type(error).__name__)

    def _skip(self) -> None:
        self._timer = None
        if self._waiting:
            first = min(self._waiting)
            self._missing |= set(range(max(self._next, first - 100), first))
            self._next = first
            self._drain()

    def _cancel(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None


class AfterHello:
    """Holds what arrives on a new connection until ``hello`` was handled, or ``patience`` seconds at most.

    ``hello`` is sent first, but it can be overtaken. What it continues would then miss a result. Without
    ``patience``, nothing is handled before it, and no more than ``MOST_HELD`` messages are kept.
    """

    MOST_HELD = 500

    def __init__(self, *, patience: float | None = 0.3) -> None:
        self._patience = patience
        self._held: list[Callable[[], None]] | None = []
        self._timer: asyncio.TimerHandle | None = None

    def run(self, handle: Callable[[], None]) -> None:
        """Handles something now, or as soon as that is allowed."""
        if self._held is None:
            handle()
            return
        if self._patience is None and len(self._held) >= self.MOST_HELD:
            return
        self._held = [*self._held, handle]
        if self._timer is None and self._patience is not None:
            self._timer = asyncio.get_running_loop().call_later(self._patience, self.open)

    def open(self) -> None:
        """Handles what was held, in the order in which it came."""
        held, self._held = self._held or [], None
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for handle in held:
            handle()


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
