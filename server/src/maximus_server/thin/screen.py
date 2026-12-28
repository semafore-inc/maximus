"""The pictures of the screen: which one counts, what it shows, and telling the device that they arrive."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import replace

from .. import messages as m
from ..changes import MOVES, moved_by_itself
from ..seeing import Area, Frame
from .desk import Desk

#: The device wants to hear at least every five seconds that its pictures arrive.
SEEN_S = 3.0
#: Pictures of the live view are deleted after ten seconds.
KEEP_S, LOOK_S = 9.0, 1.0
KEEP_LIVE, KEEP = 40, 16
#: How long after ``off`` news of the next request can still come, if it was overtaken on the way.
OVERTAKEN_S = 1.0
#: How long the names of the controls wait for their picture, if they were faster.
EARLY_S = 5.0


class Screen:
    """Takes in what the device shows. Nothing starts because of it."""

    def __init__(self, desk: Desk, over: Callable[[], None]) -> None:
        self._desk, self._over = desk, over  # ``over`` is called when the device closed the request
        self._view: str | None = None
        self._newest: int | None = None
        self._ahead: Frame | None = (
            None  # it came while the screen was off, perhaps before the news that it is on
        )
        self._displays: dict[int, int] = {}
        self._seen_timer: asyncio.TimerHandle | None = None
        self._age_timer: asyncio.TimerHandle | None = None
        self._over_timer: asyncio.TimerHandle | None = None

    @property
    def is_live(self) -> bool:
        """Whether pictures come all the time."""
        return self._view == m.LIVE

    def picture(self, frame: Frame, arrival: int | None) -> None:
        """A new picture. One that comes while the screen is off waits for the news that it is on."""
        desk = self._desk
        desk.clock.saw(frame.at, desk.now())
        if self._view == m.OFF:
            self._ahead = None if desk.frames.is_forgotten(arrival) else frame
            return
        if frame.number in self._displays:
            frame = replace(frame, display=self._displays[frame.number])
        if not desk.frames.add(frame, arrival, now=desk.now()):
            return
        self._newest = frame.number
        if self._seen_timer is None:
            self.confirm()
        desk.stir()

    def names(self, names: m.Names) -> None:
        """The controls of a picture. They may come before it."""
        if self._view == m.OFF:
            return
        frames = self._desk.frames
        if not frames.name(names.frame, names.controls):
            loop = asyncio.get_running_loop()
            loop.call_later(EARLY_S, frames.give_up_names, names.frame, names.controls)
        self._desk.stir()

    def display(self, info: m.ScreenInfo) -> None:
        """Which display a picture shows. It may come before the picture."""
        self._desk.frames.set_display(info.frame, info.display)
        self._displays = {**dict(list(self._displays.items())[-8:]), info.frame: info.display}

    def view(self, view: str) -> None:
        """What the device sends pictures for: ``live``, ``request`` or ``off``."""
        before, self._view = self._view, view
        if view == before:
            return
        ahead, self._ahead = self._ahead, None
        first = self._desk.frames.latest if before is None and view == m.OFF else None
        self._stop(self._seen_timer)
        self._seen_timer = None
        self._desk.frames.hold(KEEP_LIVE if self.is_live else KEEP)
        self._age()
        if view == m.OFF:
            self._goes_off()
            self._ahead = first  # the device names its view before its first picture, so this one overtook it
            return
        if before == m.OFF:
            self._desk.off = False
            self._desk.frames.clear()
            self._desk.look_again()
            if self.is_live and self._over_timer is not None:
                self._close()  # it was a pause, and nobody has asked for anything since
            self.asked()
        if ahead is not None:
            self.picture(ahead, None)
        self.confirm()
        self._desk.restart("screen")

    def _goes_off(self) -> None:
        self._newest = None
        self._desk.off = True
        self._desk.frames.clear()
        self._desk.look_again()
        self._desk.restart("screen_off")
        if self._desk.request is not None:
            self._over_timer = asyncio.get_running_loop().call_later(OVERTAKEN_S, self._close)

    def _close(self) -> None:
        self.asked()
        self._over()

    def asked(self) -> None:
        """The device has an open request, so it did not close the last one with the screen."""
        self._stop(self._over_timer)
        self._over_timer = None

    def leave(self) -> None:
        """The connection is gone. The device shows its screen anew."""
        if self._over_timer is not None:
            self._close()
        for timer in (self._seen_timer, self._age_timer):
            self._stop(timer)
        self._seen_timer = self._age_timer = None
        self._view, self._newest, self._ahead = None, None, None
        self._desk.off = False
        self._desk.frames.clear()
        self._desk.look_again()

    def confirm(self) -> None:
        """Names the newest picture of the live view, now and then again."""
        self._stop(self._seen_timer)
        self._seen_timer = None
        if not self.is_live or self._newest is None:
            return
        self._desk.runtime.publish(m.SEEN, m.seen_message(self._desk.epoch, self._newest))
        self._seen_timer = asyncio.get_running_loop().call_later(SEEN_S, self.confirm)

    def _age(self) -> None:
        """Deletes old pictures of the live view."""
        self._stop(self._age_timer)
        self._age_timer = None
        if self.is_live:
            self._desk.frames.expire(self._desk.now() - KEEP_S)
            self._age_timer = asyncio.get_running_loop().call_later(LOOK_S, self._age)

    @staticmethod
    def _stop(timer: asyncio.TimerHandle | None) -> None:
        if timer is not None:
            timer.cancel()


def differs(
    before: Frame | None,
    now: Frame | None,
    *,
    still_from: int = 0,
    still_to: int | None = None,
    steps: int = 1,
) -> bool:
    """Whether the screen shows something else, and not only a clock that moved on.

    No step ran between the pictures ``still_from`` and ``still_to``, which is ``before`` unless it is given.
    So what moved there moves by itself. ``steps`` is how many ran since: each may change the same place.
    """
    if before is None or now is None:
        return before is not now
    if before.number == now.number or (before.data == now.data and before.display == now.display):
        return False
    if still_to is None or now.areas is None:
        return not moved_by_itself(before, now, steps, since=still_from)
    by_itself = {_place(one) for one in now.areas if still_from < one.number <= still_to}
    new = Counter(_place(one) for one in now.areas if one.number > before.number)
    return any(place not in by_itself and often <= MOVES * steps for place, often in new.items())


def _place(area: Area) -> tuple[int, int, int, int]:
    return area.x, area.y, area.width, area.height
