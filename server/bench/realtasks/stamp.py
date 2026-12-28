"""Puts the time in front of each line that has none, as the log reader needs it.

    server ... 2>&1 | python3 server/bench/realtasks/stamp.py | tee -a server.log

It needs nothing but Python, and passes each line on at once.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime

_TIMED = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")


def stamped(lines: Iterable[str], now: Callable[[], datetime] = datetime.now) -> Iterator[str]:
    """The same lines, each with a time."""
    for line in lines:
        if _TIMED.match(line):
            yield line
        else:
            moment = now()
            yield f"{moment:%Y-%m-%d %H:%M:%S},{moment.microsecond // 1000:03d} {line}"


def main() -> None:
    """From the input to the output."""
    try:
        for line in stamped(sys.stdin):
            sys.stdout.write(line)
            sys.stdout.flush()
    except KeyboardInterrupt:  # Control+C ends the server in front of this one
        pass


if __name__ == "__main__":
    main()
