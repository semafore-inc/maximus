"""The live view: pictures that also come while nobody asks for anything.

They start nothing. All that they lead to by themselves is ``maximus.seen``, which tells the device that
somebody still looks. See "The live view" in ``contract/README.md``.
"""

from __future__ import annotations

import asyncio
import logging
import math
import secrets
from dataclasses import replace

from . import messages as m
from .conversation import Part
from .detail import Detail
from .halting import Halter
from .seeing import Frame

log = logging.getLogger("maximus.feed")

#: The device wants to hear at least this often that its pictures arrive.
SEEN_AT_MOST_S = 5.0
#: How often to say it. The rest is for a slow connection.
SEEN_S = 3.0
#: Pictures of the live view are deleted after ten seconds. That is looked at once a second.
KEEP_S, LOOK_S = 9.0, 1.0
#: The most pictures to keep, in the live view and otherwise.
KEEP_LIVE, KEEP = 40, 16
#: How long after ``off`` news of the next request can still come, if it was overtaken on the way.
OVERTAKEN_S = 1.0
#: How long a picture waits for the message that the screen is shown again, if it was faster.
AHEAD_S = 1.0
#: How long after ``off`` a picture may be from before it. All comes over one connection in order, and only
#: the server may read two tracks in another order.
LATE_S = 0.3
#: How long the names of the controls wait for their picture, if they were faster.
EARLY_S = 5.0
#: How far around the pointer a sharp view reaches, in thousandths, and how often one is asked for.
LOOK_REACH, LOOK_EVERY_S = 100, 2.0


class Feed(Halter):
    """The part of a session that looks at the screen."""

    #: What the device sends pictures for: ``live``, ``request`` or ``off``. ``None`` if it does not tell.
    _view: str | None = None
    _live_from: int = 0  # pictures up to here are from before the live view
    _newest: int | None = None  # the number to confirm. No picture is kept for it
    _seen_timer: asyncio.TimerHandle | None = None
    _age_timer: asyncio.TimerHandle | None = None
    _over_timer: asyncio.TimerHandle | None = None  # runs while the work waits to be ended by an ``off``
    #: When the device said ``off`` last. ``None`` if that was the first that it said.
    _off_since: float | None = None
    _ahead: Frame | None = None  #: A picture that overtook the end of that ``off``, perhaps.
    _ahead_timer: asyncio.TimerHandle | None = None
    _detail_shown: Detail | None = None  #: The sharp view that the model has.
    _asked_look_at: float = -math.inf  #: When a sharp view was last asked for.

    @property
    def _is_live(self) -> bool:
        return self._view == m.LIVE

    def view(self, view: m.View) -> None:
        """The device says what it sends pictures for. That starts no work."""
        self.adopt_epoch(view.epoch)
        first = self._view is None
        # After connecting, the device names its view before it sends any picture.
        ahead = self.frames.latest if first and view.view == m.OFF else self._ahead
        self._forget_ahead()
        self._turn_to(view)
        if first:
            self._off_since = None
        if ahead is not None and (first or self._view != m.OFF):
            self.picture(ahead)

    def _turn_to(self, view: m.View) -> None:
        before, self._view = self._view, view.view
        if view.view == before:
            return
        self._stop_confirming()
        self.frames.hold(KEEP_LIVE if self._is_live else KEEP)
        self._look_at_age()
        if view.view == m.OFF:
            self._screen_is_off()
            return
        if before == m.OFF:
            self._screen_is_back()
        if self._is_live:
            # On a new connection, all pictures that we have came over it, perhaps just before this message.
            self._live_from = 0 if before is None else self.frames.arrivals
            self._confirm()

    def picture(self, frame: Frame, *, arrival: int | None = None) -> None:
        """A new picture of the screen. ``arrival`` is from ``frames.arrive()``, if it came some time ago."""
        self._device_clock.saw(frame.at, self._now())
        display = self._displays.pop(frame.number, frame.display)
        if self._view == m.OFF:
            self._wait_for_view(replace(frame, display=display), arrival)
            return
        if not self.frames.add(replace(frame, display=display), arrival, now=self._now()):
            return
        self._newest = frame.number
        self._note_effects()
        if self._seen_timer is None:
            self._confirm()
        self._blind = 0
        if self._look_after is not None and self.frames.seen > self._look_after:
            self._look_after = None
        self._maybe_check()
        self._wake.set()

    def _wait_for_view(self, frame: Frame, arrival: int | None) -> None:
        """Keeps a picture for a moment that came while the screen is off. The model is not shown it.

        The device sends none then, so the message that the screen is on again must be on its way. Right
        after the ``off``, the picture may be from before it instead. That one never counts.
        """
        late = self._off_since is not None and self._now() - self._off_since < LATE_S
        if late or self.frames.is_forgotten(arrival):
            self.counters["pictures_refused"] += 1
            return
        if self._ahead is not None and self._ahead.number > frame.number:
            return
        self._forget_ahead()
        self._ahead = frame
        self._ahead_timer = asyncio.get_running_loop().call_later(AHEAD_S, self._forget_ahead)

    def _forget_ahead(self) -> None:
        if self._ahead_timer is not None:
            self._ahead_timer.cancel()
        self._ahead = self._ahead_timer = None

    def screen_info(self, info: m.ScreenInfo) -> None:
        """Which display the next picture shows."""
        self.adopt_epoch(info.epoch)
        self.frames.set_display(info.frame, info.display)
        if info.epoch == self.epoch:
            self._displays = {**dict(list(self._displays.items())[-8:]), info.frame: info.display}

    def controls(self, names: m.Names) -> None:
        """The names of the controls in a picture. No request starts or ends because of them.

        They may settle whether a step worked, see ``settling.py``.
        """
        self.adopt_epoch(names.epoch)
        if names.epoch < self.epoch or self._view == m.OFF:
            self.counters["names_refused"] += 1
            return
        if not self.frames.name(names.frame, names.controls):
            asyncio.get_running_loop().call_later(
                EARLY_S, self.frames.give_up_names, names.frame, names.controls
            )
            return
        self._maybe_check()

    # ---- a sharp view of a part ----------------------------------------------------------------

    def detail(self, part: m.DetailPart) -> None:
        """One part of a sharp view of a part of the screen. Nothing starts or ends because of it."""
        self.adopt_epoch(part.epoch)
        if part.epoch < self.epoch or self._view == m.OFF:
            self.counters["details_refused"] += 1
            return
        whole = self._details.take(part)
        if whole is not None:
            self.counters["details"] += 1
            log.debug("a sharp view came: %d bytes", len(whole.data))  # never what it shows

    def _sharp_parts(self) -> tuple[Part, ...]:
        """The sharp view for the next question, if the newest picture still looks like it and it is new."""
        latest = self.frames.latest
        found = self._details.shows(latest)
        if found is None or latest is None or found is self._detail_shown:
            return ()
        self._detail_shown = found
        return found.parts(latest.number)

    def _look_at_pointer(self) -> None:
        """Asks the device for a sharp view of what the person points at. An older device does not answer."""
        latest, point, now = self.frames.latest, self._trail.newest, self._now()
        if latest is None or point is None or point.display != latest.display or self._view == m.OFF:
            return
        if now - self._asked_look_at < LOOK_EVERY_S:
            return
        self._asked_look_at = now
        left, top = max(0, point.x - LOOK_REACH), max(0, point.y - LOOK_REACH)
        wide, high = min(1000, point.x + LOOK_REACH) - left, min(1000, point.y + LOOK_REACH) - top
        look = m.look_message(self.epoch, secrets.token_urlsafe(6), point.display, left, top, wide, high)
        self.runtime.publish(m.LOOK, look)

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

    # ---- the screen goes away and comes back ---------------------------------------------------

    def _screen_is_off(self) -> None:
        """The person paused or locked the screen, or no request is open. The device wants no work now."""
        self._newest = None
        self._off_since = self._now()
        self._replace_work("screen_off")  # the last question of a finished request may still run
        if self.task is not None:
            self._drop_queue("the screen went away")
            self._over_timer = asyncio.get_running_loop().call_later(OVERTAKEN_S, self._work_is_over)
        self._delete_pictures()

    def _screen_is_back(self) -> None:
        """Nothing from before counts. What is still to be done begins with a new picture."""
        self.frames.clear()  # one that came meanwhile, and is not put together yet
        if self._over_timer is not None and self._is_live:
            self._work_is_over()  # it was a pause, and nobody has asked for anything since
        self._asked_anew()
        if self.task is None:
            return
        self._replace_work("screen_back")  # an answer that is on its way was given without a picture
        self._look_again()
        self._briefing.note("The screen was not shown for a while. Look at the newest picture first.")
        self._go_on = True
        self._poke()

    def _asked_anew(self) -> None:
        """The device has an open request, so the work goes on."""
        if self._over_timer is not None:
            self._over_timer.cancel()
        self._over_timer = None

    def _work_is_over(self) -> None:
        """The device closed the request with the screen. It takes no more news of it."""
        self._asked_anew()
        if self.task is None:
            return
        self._close_request()
        self._briefing.note("The person paused, or the screen was locked. That request is over.")

    def _close_request(self) -> None:
        """Ends the request, and expects no answer to anything from before."""
        raise NotImplementedError

    def _leave_view(self) -> None:
        """The connection is gone. The device says anew what it sends."""
        if self._over_timer is not None:
            self._work_is_over()
        if self._view is not None:
            self._delete_pictures()
        self._view, self._newest = None, None
        self._stop_confirming()
        self._look_at_age()

    # ---- deleting pictures ---------------------------------------------------------------------

    def _delete_pictures(self) -> None:
        """Every one, also those that the model was shown."""
        self._forget_ahead()
        self.frames.clear()
        self._details.clear()
        self._delete_shown()

    def _delete_shown(self) -> None:
        """Those that the model was shown. It keeps the words, and sees the newest picture again if asked."""
        self._detail_shown = None
        self.conversation = self.conversation.without_pictures()
        self._briefing.restart(None)

    def _look_at_age(self) -> None:
        """Deletes the pictures of the live view in time. Those for an open request are deleted with it."""
        if self._age_timer is not None:
            self._age_timer.cancel()
        self._age_timer = None
        if not self._is_live:
            return
        self.frames.expire(self._now() - KEEP_S)
        self._age_timer = asyncio.get_running_loop().call_later(LOOK_S, self._look_at_age)

    def _end_task(self, how: str) -> None:
        if self._is_live:
            self._delete_shown()
        super()._end_task(how)
        self._look_at_age()  # those for the check are not needed any more

    def _picture_to_keep(self) -> Frame | None:
        """Between two requests of the live view, no conversation holds a picture."""
        return None if self._is_live and self.task is None else super()._picture_to_keep()
