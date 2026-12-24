"""Everything that happened in one run, in order. The checks in :mod:`rules` read nothing else."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Entry:
    """One thing that happened.

    ``event``    the app told the core something (``data`` is the event)
    ``effect``   the core answered (``data`` is the effect, ``cause`` the number of its event)
    ``touch``    the hands changed or pressed something on the desktop
    ``let_go``   the hands released every key and button
    ``picture``  a picture left the computer
    ``sent``     a message left the computer
    ``link``     the connection came up or was lost
    ``person``   the person did something, for reading the trace
    """

    number: int
    at: float  #: Milliseconds since the run began.
    kind: str
    data: dict[str, Any]
    cause: int | None = None


Listener = Callable[[Entry], None]


@dataclass
class Trace:
    """A growing list of entries, and whoever wants to know about new ones."""

    entries: list[Entry] = field(default_factory=list)
    listeners: list[Listener] = field(default_factory=list)

    def add(self, at: float, kind: str, data: dict[str, Any], cause: int | None = None) -> Entry:
        """Adds an entry and tells the listeners."""
        entry = Entry(len(self.entries), at, kind, data, cause)
        self.entries.append(entry)
        for listener in list(self.listeners):
            listener(entry)
        return entry

    def __iter__(self) -> Iterator[Entry]:
        return iter(self.entries)

    def events(self, name: str) -> list[Entry]:
        """The core's events with this name."""
        return [e for e in self.entries if e.kind == "event" and e.data["event"] == name]

    def effects(self, name: str) -> list[Entry]:
        """The core's effects with this name."""
        return [e for e in self.entries if e.kind == "effect" and e.data["effect"] == name]

    def of(self, kind: str) -> list[Entry]:
        """Entries of one kind."""
        return [e for e in self.entries if e.kind == kind]

    def save(self, path: Path) -> None:
        """Writes one JSON line per entry."""
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = (
            json.dumps({"n": e.number, "at": round(e.at, 1), "kind": e.kind, "cause": e.cause, **e.data})
            for e in self.entries
        )
        path.write_text("\n".join(lines) + "\n")
