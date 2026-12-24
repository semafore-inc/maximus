"""The live view: pictures that also come while nobody asks for anything.

They start nothing. All that they lead to by themselves is ``maximus.seen``, which tells the device that
somebody still looks. See "The live view" in ``contract/README.md``.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace

from . import messages as m
from .listener import Listener
from .seeing import Frame

#: The device wants to hear at least this often that its pictures arrive.
SEEN_AT_MOST_S = 5.0
#: How often to say it. The rest is for a slow connection.
SEEN_S = 3.0


class Feed(Listener):
    """The part of a session that looks at the screen."""

    #: What the device sends pictures for: ``live``, ``request`` or ``off``. ``None`` if it does not tell.
    _view: str | None = None
    _live_from: int = 0  # pictures up to here are from before the live view
    _newest: int | None = None  # the number to confirm. No picture is kept for it
    _seen_timer: asyncio.TimerHandle | None = None

    @property
    def _is_live(self) -> bool:
        return self._view == m.LIVE

    def view(self, view: m.View) -> None:
        """The device says what it sends pictures for. That starts no work."""
        self.adopt_epoch(view.epoch)
        before, self._view = self._view, view.view
        if view.view == before:
            return
        self._stop_confirming()
        if self._is_live:
            # On a new connection, all pictures that we have came over it, perhaps just before this message.
            self._live_from = 0 if before is None else self.frames.arrivals
            self._confirm()
        elif self.task is None:
            self._seen_before = self.frames.arrivals

    def picture(self, frame: Frame, *, arrival: int | None = None) -> None:
        """A new picture of the screen. ``arrival`` is from ``frames.arrive()``, if it came some time ago."""
        display = self._displays.pop(frame.number, frame.display)
        if not self.frames.add(replace(frame, display=display), arrival):
            return
        self._newest = frame.number
        if self._seen_timer is None:
            self._confirm()
        self._blind = 0
        if self._look_after is not None and self.frames.seen > self._look_after:
            self._look_after = None
        self._maybe_check()
        self._wake.set()

    def screen_info(self, info: m.ScreenInfo) -> None:
        """Which display the next picture shows."""
        self.adopt_epoch(info.epoch)
        self.frames.set_display(info.frame, info.display)
        if info.epoch == self.epoch:
            self._displays = {**dict(list(self._displays.items())[-8:]), info.frame: info.display}

    def adopt_epoch(self, epoch: int) -> None:
        """A higher epoch means that Stop was pressed."""
        raise NotImplementedError

    def _has_current_picture(self) -> bool:
        """In the live view, the newest picture is what the person sees, however long nothing has changed."""
        if self._is_live:
            return self.frames.latest is not None and self.frames.seen > self._live_from
        return super()._has_current_picture()

    # ---- telling the device that its pictures arrive -------------------------------------------

    def _confirm(self) -> None:
        """Names the newest picture, now and then again, also if no new one comes."""
        self._stop_confirming()
        if not self._is_live or self._newest is None:
            return
        self.runtime.publish(m.SEEN, m.seen_message(self.epoch, self._newest))
        self._seen_timer = asyncio.get_running_loop().call_later(SEEN_S, self._confirm)

    def _stop_confirming(self) -> None:
        if self._seen_timer is not None:
            self._seen_timer.cancel()
        self._seen_timer = None

    def _leave_view(self) -> None:
        """The connection is gone. The device says anew what it sends."""
        self._view, self._newest = None, None
        self._stop_confirming()
