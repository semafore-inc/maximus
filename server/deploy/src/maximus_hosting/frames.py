"""Where messages end in what the runtime sends, so that a connection can be closed between two of them.

The front carries bytes and does not look into messages. It only follows their lengths.
"""

from __future__ import annotations

import struct

GOING_AWAY = 1001
POLICY = 1008
BROKEN = 1011
AGAIN = 1013


class Frames:
    """Follows the frames of one direction. The server's own frames are never masked."""

    def __init__(self) -> None:
        self._head = b""
        self._left = 0

    @property
    def between(self) -> bool:
        """Whether the last frame is complete and the next has not begun."""
        return not self._head and self._left == 0

    def follow(self, data: bytes, *, to_the_end_of_one: bool = False) -> int:
        """Goes through ``data`` and returns how much of it was read: all, or up to the end of a frame."""
        at = 0
        while at < len(data):
            if self._left:
                step = min(self._left, len(data) - at)
                self._left -= step
                at += step
            else:
                self._head += data[at : at + 1]
                at += 1
                self._measure()
            if to_the_end_of_one and self.between:
                return at
        return at

    def _measure(self) -> None:
        head = self._head
        if len(head) < 2:
            return
        size = head[1]
        if size > 127:
            raise ValueError("a server frame must not be masked")
        longer = {126: 2, 127: 8}.get(size, 0)
        if len(head) < 2 + longer:
            return
        self._left = int.from_bytes(head[2:], "big") if longer else size
        self._head = b""


def close_frame(code: int, reason: str) -> bytes:
    """A frame that ends the connection and says why."""
    body = struct.pack("!H", code) + reason.encode()[:123]
    return bytes((0x88, len(body))) + body
