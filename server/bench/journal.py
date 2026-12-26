"""Keeps every result the moment it is known, so that a stopped run loses nothing and can go on later."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

FORMAT = 1


class OtherRun(ValueError):
    """The file belongs to a run that was set up differently, so its results cannot be added to."""


class Journal:
    """A file with one JSON object a line. The first says how the run was set up."""

    def __init__(self, path: Path, setup: Mapping[str, Any]) -> None:
        """Starts the file, or goes on with it when it was set up in the same way."""
        self.path = path
        self._found: dict[tuple[str, str], Any] = {}
        path.parent.mkdir(parents=True, exist_ok=True)
        wanted = json.loads(json.dumps(dict(setup)))
        if path.exists() and path.stat().st_size:
            old, records = read(path)
            different = sorted(k for k in {*old, *wanted} if old.get(k) != wanted.get(k))
            if different:
                raise OtherRun(f"{path.name} was set up differently: {', '.join(different)}")
            self._found = records
            _cut_half_line(path)
            self._file = path.open("a", encoding="utf-8")
        else:
            self._file = path.open("w", encoding="utf-8")
            self._write({"format": FORMAT, "setup": wanted})
        self.setup = wanted

    def add(self, kind: str, key: str, record: object) -> None:
        """Saves one result. It is on the disk when this returns."""
        self._write({"kind": kind, "key": key, "record": record})
        self._found[kind, key] = json.loads(json.dumps(record))

    def has(self, kind: str, key: str) -> bool:
        """Whether this result was saved, now or in an earlier run."""
        return (kind, key) in self._found

    def all(self, kind: str) -> dict[str, Any]:
        """Every saved result of a kind, by its key."""
        return {key: record for (of, key), record in self._found.items() if of == kind}

    def _write(self, line: Mapping[str, Any]) -> None:
        self._file.write(json.dumps(line, ensure_ascii=False) + "\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    def close(self) -> None:
        """Closes the file."""
        self._file.close()


def read(path: Path) -> tuple[dict[str, Any], dict[tuple[str, str], Any]]:
    """How the run was set up, and its results. A last line that was cut off is left out."""
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    whole = [json.loads(line) for line in lines[:-1] if line]
    if not whole or whole[0].get("format") != FORMAT:
        raise ValueError(f"{path} is not a journal of format {FORMAT}")
    return whole[0]["setup"], {(line["kind"], line["key"]): line["record"] for line in whole[1:]}


def _cut_half_line(path: Path) -> None:
    content = path.read_bytes()
    end = content.rfind(b"\n") + 1
    if end < len(content):
        os.truncate(path, end)
