"""An asyncio loop whose clock jumps to the next timer, so a long script runs at once.

It is for code that waits only on timers. Real network calls need a normal loop.
"""

from __future__ import annotations

import asyncio
import selectors
from collections.abc import Coroutine
from functools import partial
from typing import Any, TypeVar

T = TypeVar("T")

#: No script takes a day. One that does waits for something that will never happen.
LIMIT_S = 24 * 3600.0
#: A real clock is far from 0. Near 0, a time that nobody has set looks like a moment ago, which hides faults.
LATE_S = 1_000_000.0


class _JumpingSelector(selectors.SelectSelector):
    def __init__(self, start: float) -> None:
        super().__init__()
        self.now, self._end = start, start + LIMIT_S

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        if timeout is None:
            raise RuntimeError("nothing is scheduled: the script would wait for ever")
        self.now += max(0.0, timeout)
        if self.now > self._end:
            raise RuntimeError("the script has waited for a day: what it waits for never happens")
        return super().select(0)


class VirtualLoop(asyncio.SelectorEventLoop):
    """See the module text."""

    def __init__(self, start: float = 0.0) -> None:
        self._jumping = _JumpingSelector(start)
        super().__init__(self._jumping)

    def time(self) -> float:
        """Seconds on the virtual clock."""
        return self._jumping.now


def run_virtual(main: Coroutine[Any, Any, T], *, start: float = 0.0) -> T:
    """Runs ``main`` to its end on a virtual clock that begins at ``start``."""
    with asyncio.Runner(loop_factory=partial(VirtualLoop, start)) as runner:
        return runner.run(main)
