"""For how long each session has had an open request, and for how long it has done nothing.

The sign-in service counts the first against the limit of a day. So it has to come from here, not from the Mac. What
is not known counts as open: when the live server cannot tell, and when this report does not arrive.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

log = logging.getLogger("maximus.hosting")

#: How often it is seen whether a request is open.
LOOK = 0.25
#: How often the report is written, where nobody can ask for it.
TELL = 10.0
#: How long the last word about a session that is over is repeated.
KEEP = 120.0
#: A line of the output that begins with this is a report. No other program's output can begin a line.
MARK = "MAXIMUS_OPEN "


@dataclass(frozen=True)
class _Session:
    name: str | None  #: Outside. Without one, nobody asks about it.
    looked: float
    seconds: float = 0.0
    open: bool = True
    quiet_since: float | None = None


class Meter:
    """Keeps the time of all sessions. They have their secret names here, and are reported under the ones outside."""

    def __init__(self, is_open: Callable[[str], bool] | None, clock: Callable[[], float] = time.monotonic) -> None:
        if is_open is None:
            log.warning("this live server does not say when a request is open, so all connected time counts as that")
        self._is_open = is_open
        self._clock = clock
        self._now: Mapping[str, _Session] = {}
        self._over: Mapping[str, tuple[float, float]] = {}  # the seconds, and when it ended

    def begin(self, inside: str, name: str | None) -> None:
        """A session was let in."""
        self._now = {**self._now, inside: _Session(name, self._clock())}

    def end(self, inside: str) -> None:
        """Its connection is gone."""
        last = self._seen(inside, self._now[inside])
        self._now = {key: one for key, one in self._now.items() if key != inside}
        if last.name is not None:
            self._over = {**self._over, last.name: (last.seconds, self._clock())}

    def look(self) -> None:
        """Counts the time since the last look."""
        self._now = {inside: self._seen(inside, one) for inside, one in self._now.items()}
        now = self._clock()
        self._over = {name: last for name, last in self._over.items() if now - last[1] < KEEP}

    def _seen(self, inside: str, before: _Session) -> _Session:
        now, is_open = self._clock(), self._ask(inside)
        passed = now - before.looked if is_open or before.open else 0.0  # rounded up to a whole look
        quiet = None if is_open else before.quiet_since if before.quiet_since is not None else now
        return replace(before, looked=now, seconds=before.seconds + passed, open=is_open, quiet_since=quiet)

    def _ask(self, inside: str) -> bool:
        if self._is_open is None:
            return True
        try:
            return bool(self._is_open(inside))
        except Exception as error:
            log.error("cannot see whether a request is open: %s", type(error).__name__)
            return True

    def quietest(self, seconds: float) -> str | None:
        """The session that has done nothing for the longest time, if that is at least this long."""
        now = self._clock()
        quiet = {key: one.quiet_since for key, one in self._now.items() if one.quiet_since is not None}
        first = min(quiet, key=lambda key: quiet[key], default=None)
        return first if first is not None and now - quiet[first] >= seconds else None

    def report(self) -> dict[str, dict[str, float]]:
        """Seconds with an open request since each session began: of those that are here, and of those just over."""
        self.look()
        here = {one.name: round(one.seconds, 1) for one in self._now.values() if one.name is not None}
        return {"open": here, "over": {name: round(last[0], 1) for name, last in self._over.items()}}

    def line(self, wall: Callable[[], float] = time.time) -> str | None:
        """The report as one line of output, with the time of day. ``None`` if there is nothing to say."""
        report = self.report()
        if not any(report.values()):
            return None
        return MARK + json.dumps({"v": 1, "at": round(wall(), 1), **report}, separators=(",", ":"))

    async def run(self, each: Callable[[], None], *, tell: bool) -> None:
        """Looks again and again, and calls ``each`` after it. Never returns."""
        told = self._clock()
        while True:
            self.look()
            each()
            if tell and self._clock() - told >= TELL:
                told = self._clock()
                self.tell()
            await asyncio.sleep(LOOK)

    def tell(self) -> None:
        """Writes the report to the output, where a platform's own interface lets the sign-in service read it."""
        if (line := self.line()) is not None:
            print(line, flush=True)
