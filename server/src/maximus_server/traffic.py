"""Who uses the model server just now. Every session of this process shares one of these.

Somebody who watches a download can wait a moment. Somebody who has just spoken cannot.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


class Traffic:
    """Counts what is under way."""

    def __init__(self) -> None:
        self._questions = 0
        self._looks = 0

    @property
    def is_quiet(self) -> bool:
        """Whether nobody is being answered, so that a session that only watches may ask."""
        return not self._questions and not self._looks

    @contextmanager
    def question(self) -> Iterator[None]:
        """While the model answers what a person said, or works on it."""
        self._questions += 1
        try:
            yield
        finally:
            self._questions -= 1

    @contextmanager
    def look(self) -> Iterator[None]:
        """While the model looks whether something has happened."""
        self._looks += 1
        try:
            yield
        finally:
            self._looks -= 1
