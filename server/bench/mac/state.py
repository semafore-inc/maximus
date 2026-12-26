"""What is there before and after a run: the test folder, the open windows, and what two programs show.

Titles of windows are never read. A window is its number, its program and its place.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

#: Written by macOS and by us, not by a task.
IGNORED = frozenset({".DS_Store", ".maximus-test-folder"})


@dataclass(frozen=True)
class Box:
    """A place on the main display, in points from its upper left corner."""

    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Window:
    number: int
    app: str
    box: Box


@dataclass(frozen=True)
class State:
    """One look. ``None`` as the content of a path means that it is a folder."""

    files: Mapping[str, bytes | None] = field(default_factory=lambda: MappingProxyType({}))
    windows: tuple[Window, ...] = ()
    room: Box = Box(0, 0, 0, 0)  #: The main display without the menu bar and the Dock.
    own: frozenset[int] = frozenset()  #: The windows that were opened for this run.
    calculator: str | None = None  #: What Calculator shows as its result. ``None``: nobody has read it.
    pages: tuple[str, ...] | None = None  #: The test pages that can be seen. ``None``: nobody has read it.
    private: bool | None = (
        None  #: Whether the browser's window is a private one. ``None``: nobody has looked.
    )


def to_json(state: State) -> dict[str, Any]:
    return {
        "files": {
            path: None if content is None else base64.b64encode(content).decode()
            for path, content in state.files.items()
        },
        "windows": [[w.number, w.app, w.box.x, w.box.y, w.box.width, w.box.height] for w in state.windows],
        "room": [state.room.x, state.room.y, state.room.width, state.room.height],
        "own": sorted(state.own),
        "calculator": state.calculator,
        "pages": None if state.pages is None else list(state.pages),
        "private": state.private,
    }


def from_json(found: Mapping[str, Any]) -> State:
    pages = found["pages"]
    return State(
        files={
            path: None if content is None else base64.b64decode(content)
            for path, content in found["files"].items()
        },
        windows=tuple(Window(number, app, Box(*box)) for number, app, *box in found["windows"]),
        room=Box(*found["room"]),
        own=frozenset(found["own"]),
        calculator=found["calculator"],
        pages=None if pages is None else tuple(pages),
        private=found["private"],
    )
