"""An asyncio loop whose clock jumps to the next timer, so a long script runs at once.

It is for code that waits only on timers. Real network calls need a normal loop.
"""

from __future__ import annotations

import asyncio
import selectors
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")

#: No script takes a day. One that does waits for something that will never happen.
LIMIT_S = 24 * 3600.0


class _JumpingSelector(selectors.SelectSelector):
    def __init__(self) -> None:
        super().__init__()
        self.now = 0.0

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        if timeout is None:
            raise RuntimeError("nothing is scheduled: the script would wait for ever")
        self.now += max(0.0, timeout)
        if self.now > LIMIT_S:
            raise RuntimeError("the script has waited for a day: what it waits for never happens")
        return super().select(0)


class VirtualLoop(asyncio.SelectorEventLoop):
    """See the module text."""

    def __init__(self) -> None:
        self._jumping = _JumpingSelector()
        super().__init__(self._jumping)

    def time(self) -> float:
        """Seconds on the virtual clock."""
        return self._jumping.now


def run_virtual(main: Coroutine[Any, Any, T]) -> T:
    """Runs ``main`` to its end on a virtual clock."""
    with asyncio.Runner(loop_factory=VirtualLoop) as runner:
        return runner.run(main)
