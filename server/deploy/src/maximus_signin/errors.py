"""What the app is told when something is not possible."""

from __future__ import annotations

from collections.abc import Mapping


class No(Exception):
    """A refusal. ``code`` is part of the interface, and says nothing about anybody else."""

    def __init__(self, status: int, code: str, data: Mapping[str, int | None] | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.data = data  #: When to ask again, for example.


class Unreachable(Exception):
    """The identity provider or the platform did not answer as expected. The text is safe to log."""
