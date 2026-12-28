"""Shows one try at a made-up task from beginning to end, with everything that the server logs."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from unittest.mock import patch

from .play import START_S, Factory, Went, play_once
from .scene import Scenario

Show = Callable[[str], None]


def _now() -> float:
    return asyncio.get_running_loop().time() - START_S


class _Lines(logging.Handler):
    def __init__(self, show: Show) -> None:
        super().__init__()
        self._show = show

    def emit(self, record: logging.LogRecord) -> None:
        self._show(f"    {record.name}: {record.getMessage()}")


@contextmanager
def _logged(show: Show) -> Iterator[None]:
    """With the log of the server, and in it the words and lines. All of them are made up here."""
    log, lines = logging.getLogger("maximus"), _Lines(show)
    level = log.level
    log.addHandler(lines)
    log.setLevel(logging.INFO)
    try:
        with patch.dict(os.environ, {"MAXIMUS_LOG_TEXT": "yes"}):
            yield
    finally:
        log.removeHandler(lines)
        log.setLevel(level)


def traced(scenario: Scenario, factory: Factory, seed: int, show: Show = print) -> Went:
    """One try, told line by line."""

    def timed(line: str) -> None:
        show(f"{_now():7.2f} {line}")

    with _logged(timed):
        return play_once(scenario, factory, seed, timed)
