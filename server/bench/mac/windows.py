"""Which windows are open, and where. Only reads a list that every program may read without a permission."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from typing import Any

from .state import Box, Window

#: Titles are not asked for. A menu, a notification and the desktop are on other layers than ordinary windows.
_LOOK = """
ObjC.import('CoreGraphics'); ObjC.import('AppKit');
var all = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17, 0)));
var screen = $.NSScreen.screens.js[0], frame = screen.frame, room = screen.visibleFrame;
function ordinary(w) { return w.kCGWindowLayer === 0 && w.kCGWindowAlpha > 0 }
function place(w) {
  var b = w.kCGWindowBounds;
  return [w.kCGWindowNumber, w.kCGWindowOwnerName || '', b.X, b.Y, b.Width, b.Height];
}
var top_ = frame.size.height - room.origin.y - room.size.height;
JSON.stringify({
  windows: all.filter(ordinary).map(place),
  room: [room.origin.x, top_, room.size.width, room.size.height]
})
"""
_TIMEOUT_S = 10.0

Run = Callable[[list[str]], str]


def _run(command: list[str]) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=_TIMEOUT_S, check=True)  # noqa: S603
    return done.stdout


def look(run: Run = _run) -> tuple[tuple[Window, ...], Box]:
    """The ordinary windows on the screen, and the room on the main display."""
    found: dict[str, Any] = json.loads(run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _LOOK]))
    windows = (Window(int(number), str(app), Box(*box)) for number, app, *box in found["windows"])
    return tuple(sorted(windows, key=lambda w: w.number)), Box(*found["room"])


def show(app: str, path: str, run: Run = _run) -> None:
    """Opens a file or folder of the run in this program, as a double click does."""
    run(["/usr/bin/open", "-a", app, path])
