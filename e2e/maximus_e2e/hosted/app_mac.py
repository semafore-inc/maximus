"""The simulated Mac with the app's real connection, the live view and the names of the controls, as the app has them."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, cast

from ..link import Link
from ..mac import Mac, MacOptions
from ..trace import Trace
from . import screens
from .app_link import AppLink, Place

#: What a new installation of the app gives to the core.
SETTINGS = {"view": "live", "live_rate": 10}
#: The app reads the controls once nothing has changed for this long.
QUIET_S = 0.25


@dataclass(frozen=True)
class Shown:
    """What the person read about the connection, and when."""

    at: float
    state: str
    words: str


class AppMac(Mac):
    """See the module text. Its clock is the one that the app uses, because words and pictures are compared by it."""

    link: AppLink  # type: ignore[assignment]

    def __init__(self, place: Place, trace: Trace, options: MacOptions) -> None:
        self._place = place
        self.connection: list[Shown] = []
        self.problems: list[str] = []
        self.ready_at: list[float] = []  #: When the server was ready, for each connection.
        self.hello_at: list[float] = []  #: When the core greeted it.
        self._names = False
        self._named = 0
        super().__init__("", trace, options)

    def _make_link(self, url: str) -> Link:
        return cast(Link, AppLink(self._place, self._said))

    def now(self) -> float:
        """Milliseconds on the clock that the app uses for everything."""
        return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW) / 1e6

    async def begin(self) -> None:
        """Starts the app's side. Nothing is connected yet."""
        await self.link.start()
        self.tell({"event": "screen", "paused": False, "available": True})

    def _said(self, name: str, said: dict[str, Any]) -> None:
        if self._closed:
            return
        if name == "link":
            words = said["words"] + (f". {said['settings']}" if said["settings"] else "")
            self.connection.append(Shown(self.now(), said["state"], words))
        elif name == "problem":
            self.problems.append(said["words"])
        elif name == "connection":
            self._came_or_went(said["up"])
        else:
            if name == "ready":
                self.ready_at.append(self.now())
            self._from_server(f"maximus.{name}", said["message"])

    def _came_or_went(self, up: bool) -> None:
        if not up:
            self._lost()
            return
        self._next_picture = 0.0
        self.resumed = None
        self.trace.add(self.now(), "link", {"up": True})
        self.tell({"event": "connection", "up": True, **({"resume": self._resume} if self._resume else {})})

    # ---- what the core wants -----------------------------------------------------------------------

    def _carry_out(self, effect: dict[str, Any]) -> None:
        if effect["effect"] == "capture":
            self._names = bool(effect.get("names"))
            self.link.pace(effect.get("rate"))
            if effect["on"] == self.capturing:
                self._name_later()
                return
        if effect["effect"] == "epoch" and effect["epoch"] != self.epoch:
            self.link.drop(stopped=True)
        super()._carry_out(effect)
        if effect["effect"] == "send" and effect["track"] == "maximus.view" and effect["payload"]["view"] != "off":
            self.show_again()  # from here on, the server counts only new pictures

    def send(self, track: str, payload: dict[str, Any]) -> None:
        """Sends a message to the server."""
        if track == "maximus.hello":
            self.hello_at.append(self.now())
        super().send(track, payload)

    def _cancel_pictures(self) -> None:
        super()._cancel_pictures()
        if self.link.up:
            self.link.drop(stopped=False)

    def _show(self) -> None:
        super()._show()
        self._name_later()

    def _name_later(self) -> None:
        if self._names and self.pictures > self._named:
            number, state = self.pictures, self.state
            self.after(QUIET_S, lambda: self._name(number, state))

    def _name(self, number: int, state: Any) -> None:
        """Names the controls of a picture, if it still shows the screen as it is."""
        if not self._names or number != self.pictures or number <= self._named or state is not self.state:
            return
        self._named = number
        self.tell({"event": "names", "frame": number, "complete": True, "controls": screens.names(state)})

    async def wait_until_ready(self, seconds: float) -> None:
        """Waits for the server's first word on a new connection."""
        async with asyncio.timeout(seconds):
            while not (self.link.up and self.resumed is not None):
                await asyncio.sleep(0.01)
