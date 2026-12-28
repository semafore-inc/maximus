"""A sharp view of a part of the screen, with every pixel that the display has there.

A picture of the whole screen is made smaller before it leaves the device, and small controls are lost in it.
The device adds a view of the place of each step, and the server can ask for one with ``maximus.look``. A view
comes in parts, because one message of the runtime holds 16 KiB. It is kept in memory only, shown to the model
next to the picture that it belongs to, and deleted with the pictures. Nothing starts or ends because of it,
and no place is ever counted in it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import messages as m
from .conversation import Part, Sharp
from .seeing import Area, Frame

MAX_BYTES, MAX_PARTS = m.MAX_DETAIL_BYTES, m.MAX_DETAIL_PARTS
#: How a JPEG picture begins.
_JPEG = b"\xff\xd8\xff"


@dataclass(frozen=True)
class Detail:
    """One view: a part of a display in thousandths of it, as it was at picture ``frame``."""

    frame: int
    display: int
    x: int
    y: int
    w: int
    h: int
    data: bytes = field(repr=False)
    look: str | None = None

    def touches(self, area: Area) -> bool:
        """Whether an area that changed lies in the part that this shows."""
        return (
            area.x < self.x + self.w
            and self.x < area.x + area.width
            and area.y < self.y + self.h
            and self.y < area.y + area.height
        )

    def parts(self, picture: int) -> tuple[Part, ...]:
        """How it is shown to the model, next to the picture of that number."""
        told = (
            f"a sharper view of picture {picture}, from {self.x} {self.y} to {self.x + self.w} "
            f"{self.y + self.h}. It is only for reading. Places are those of the whole picture:"
        )
        return told, Sharp(picture, "image/jpeg", self.data)


@dataclass
class _Open:
    """A view whose parts are still coming."""

    number: int
    about: m.DetailAbout
    of: int
    pieces: list[bytes]


class Details:
    """Puts the parts of a view together, and keeps the newest view."""

    def __init__(self) -> None:
        self.newest: Detail | None = None
        self._open: _Open | None = None

    def take(self, part: m.DetailPart) -> Detail | None:
        """Takes one part. Returns the view if this was its last one."""
        found = self._open
        if part.about is not None:
            self._open = _Open(part.detail, part.about, part.of, [part.data])
        elif found is not None and (found.number, found.of, len(found.pieces)) == (
            part.detail,
            part.of,
            part.part,
        ):
            found.pieces.append(part.data)
        else:
            if found is not None and found.number == part.detail:
                self._open = None  # a part is missing, so the rest is of no use
            return None
        return self._finish()

    def _finish(self) -> Detail | None:
        found = self._open
        if found is None:
            return None
        if sum(len(piece) for piece in found.pieces) > MAX_BYTES:
            self._open = None
            return None
        if len(found.pieces) < found.of:
            return None
        self._open, data, about = None, b"".join(found.pieces), found.about
        if not data.startswith(_JPEG):
            return None
        self.newest = Detail(about.frame, about.display, about.x, about.y, about.w, about.h, data, about.look)
        return self.newest

    def shows(self, latest: Frame | None) -> Detail | None:
        """The newest view, if the newest picture still looks like it in that part."""
        view = self.newest
        if view is None or latest is None or view.display != latest.display:
            return None
        if latest.number <= view.frame:
            return view
        if latest.areas is None or latest.since > view.frame:
            return None  # nobody knows what changed since
        changed = any(area.number > view.frame and view.touches(area) for area in latest.areas)
        return None if changed else view

    def clear(self) -> None:
        """Forgets the view, and what has come of the next one."""
        self.newest = self._open = None
