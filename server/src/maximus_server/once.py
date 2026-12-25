"""Reads each text only once while one message is handled, however many rules look at it.

Nothing is kept after the message: these are the words of a person, and the process serves many.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps
from typing import Any, TypeVar

T = TypeVar("T")


class _Known(threading.local):
    """What was read for the message that is handled now. Not a context variable: a timer would keep that."""

    texts: dict[tuple[Any, str], Any] | None = None


_known = _Known()


@contextmanager
def one_message() -> Iterator[None]:
    """While this is open, a function marked with ``once`` keeps what it found. Nothing in it may wait."""
    if _known.texts is not None:  # one handler called another
        yield
        return
    _known.texts = {}
    try:
        yield
    finally:
        _known.texts = None


def once(read: Callable[[str], T]) -> Callable[[str], T]:
    """For a function whose answer depends on nothing but the text, and that nobody can change."""

    @wraps(read)
    def reads(text: str) -> T:
        texts = _known.texts
        if texts is None:
            return read(text)
        if (read, text) not in texts:
            texts[read, text] = read(text)
        found: T = texts[read, text]
        return found

    return reads
