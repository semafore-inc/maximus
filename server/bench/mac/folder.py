"""The test folder. Nothing outside it is written or deleted. It is only emptied if it carries our mark."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from pathlib import Path

from .state import IGNORED

MARK = ".maximus-test-folder"
MOST_BYTES = 1_000_000  #: A file of a task has a few lines. A bigger one is only noted as such.


class NotOurs(Exception):
    """This folder may hold something of the person's, so it stays as it is."""


def make(root: Path) -> None:
    """Makes the folder and marks it. One that is there already has to be empty, or marked before."""
    if root.is_symlink():
        raise NotOurs(f"{root} is a link to another place")
    root.mkdir(parents=True, exist_ok=True)
    if (root / MARK).is_symlink():
        raise NotOurs(f"the mark in {root} is a link to another place")
    if (root / MARK).exists():
        return
    if any(entry.name not in IGNORED for entry in root.iterdir()):
        raise NotOurs(f"{root} is not empty and was not made by this program")
    (root / MARK).write_text("Files in this folder are deleted before every test run.\n")


def reset(root: Path, files: Mapping[str, bytes | None]) -> None:
    """Empties the folder and puts these files into it."""
    check(root)
    for path in files:
        _inside(root, path)
    for entry in root.iterdir():
        if entry.name == MARK:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)  # does not follow links
        else:
            entry.unlink()
    for path, content in files.items():
        place = _inside(root, path)
        if content is None:
            place.mkdir(parents=True, exist_ok=True)
        else:
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(content)


def check(root: Path) -> None:
    """Refuses every folder that this program did not make."""
    mark = root / MARK
    if root.is_symlink() or mark.is_symlink() or not mark.is_file():
        raise NotOurs(f"{root} was not made by this program")


def _inside(root: Path, path: str) -> Path:
    parts = Path(path).parts
    if not parts or Path(path).is_absolute() or ".." in parts:
        raise NotOurs(f"{path} is not in the test folder")
    return root / path


def read(root: Path) -> dict[str, bytes | None]:
    """Everything in the folder. A link, and a file that is too big, have a note as their content."""
    check(root)
    found: dict[str, bytes | None] = {}
    for where, folders, names in os.walk(root):
        here = Path(where)
        for name in (*folders, *names):
            if name in IGNORED:
                continue
            place = here / name
            path = place.relative_to(root).as_posix()
            if place.is_symlink():
                found[path] = b"(a link)"
            elif place.is_dir():
                found[path] = None
            else:
                size = place.stat().st_size
                found[path] = place.read_bytes() if size <= MOST_BYTES else f"({size} bytes)".encode()
    return found
