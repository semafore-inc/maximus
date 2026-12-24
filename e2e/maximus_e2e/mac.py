"""The simulated Mac: carries out what the core says, as the Mac app does, on the made-up desktop.

It decides nothing about safety. When the app and this file could do more to be safe, such as letting go before the
core is asked, this file leaves it out, so that a mistake in the core shows.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from bench.world import State

from . import desktop
from .core import Core
from .hands import Hands, Pace
from .link import Link
from .trace import Entry, Trace

#: Called when a question appears, with the effect.
OnQuestion = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class MacOptions:
    """How this Mac behaves."""

    settings: dict[str, Any] = field(default_factory=dict)
    pace: Pace = field(default_factory=Pace)
    #: How often the control is read again while a question shows. The Mac app does it every second.
    watch: float = 1.0
    #: Until a change on the desktop is in a picture, in seconds.
    show: float = 0.06
    start: State = field(default_factory=lambda: dict(desktop.START))
    # Three things that neither the contract nor the Mac app asks for. Without them the server can wait for ever, see
    # tests/test_faults.py. They are on elsewhere so that these known faults do not hide others.
    #: Send the picture again after this many seconds without a change. None never does, like the Mac app.
    repeat_picture: float | None = 0.8
    #: After ``maximus.hello``, keep everything back until ``maximus.ready``.
    wait_for_ready: bool = True
    #: After a reconnection, say the last words again. Otherwise the server may never hear that a sentence ended.
    repeat_words: bool = True


#: Exactly what the contract asks for and what the Mac app does.
AS_THE_APP: dict[str, Any] = {"repeat_picture": None, "wait_for_ready": False, "repeat_words": False}


class Mac:
    """One computer with one core and at most one connection."""

    def __init__(self, url: str, trace: Trace, options: MacOptions | None = None) -> None:
        self.options = options or MacOptions()
        self.trace = trace
        self.state: State = dict(self.options.start)
        self.core = Core(self.options.settings)
        self.link = Link(url, self._from_server, self._lost)
        self.hands = Hands(self.options.pace, lambda: self.state, self.change, self._touched, self._report)
        self.epoch = 0
        self.capturing = False
        self.bar: tuple[str, str] = ("idle", "")
        self.question: dict[str, Any] | None = None
        self.on_question: OnQuestion | None = None
        self.drawings: list[dict[str, Any]] = []
        self.pictures = 0
        self.resumed: bool | None = None
        self._resume: str | None = None
        self._last_words: dict[str, tuple[float, dict[str, Any]]] = {}  # by utterance, with the time
        self._lost_at = 0.0
        self._held: list[tuple[str, dict[str, Any]]] | None = None  # until the server is ready
        self._zero = time.monotonic()
        self._waiting: deque[dict[str, Any]] = deque()
        self._handling = False
        self._cause: int | None = None
        self._asked: dict[str, Any] | None = None  # the look that led to the question
        self._last_reading: dict[str, Any] = {}
        self._next_picture = 0.0
        self._picture_timer: asyncio.TimerHandle | None = None
        self._repeat_timer: asyncio.TimerHandle | None = None
        self._timers: set[asyncio.TimerHandle] = set()
        self._closed = False

    # ---- time --------------------------------------------------------------------------------------

    def now(self) -> float:
        """Milliseconds on this Mac's clock, which never goes back."""
        return (time.monotonic() - self._zero) * 1000

    def after(self, seconds: float, do: Callable[[], None]) -> None:
        """Runs something later, unless the Mac is closed first."""

        def run() -> None:
            self._timers.discard(timer)
            if not self._closed:
                do()

        timer = asyncio.get_running_loop().call_later(max(0.0, seconds), run)
        self._timers.add(timer)

    # ---- the core ----------------------------------------------------------------------------------

    def tell(self, event: dict[str, Any]) -> None:
        """Gives the core an event and carries out its effects. Events that come up meanwhile wait their turn."""
        self._waiting.append(event)
        if self._handling:
            return
        self._handling = True
        try:
            while self._waiting and not self._closed:
                following = self._waiting.popleft()
                cause = self.trace.add(self.now(), "event", following).number
                effects = self.core.handle(following, int(self.now()))
                for effect in effects:
                    self.trace.add(self.now(), "effect", effect, cause)
                    self._carry_out(effect)
        finally:
            self._handling = False

    def _carry_out(self, effect: dict[str, Any]) -> None:
        match effect["effect"]:
            case "check_target":
                self.after(self.options.pace.read, lambda: self._look(effect))
            case "perform":
                self.hands.perform(effect["id"], effect["action"])
            case "release_all":
                self.trace.add(self.now(), "let_go", {})
                self.hands.release_all()
            case "draw":
                self.drawings.append(effect["action"])
            case "clear":
                ids = effect.get("ids")
                self.drawings = [d for d in self.drawings if ids is not None and d["id"] not in ids]
            case "approval_show":
                self._show_question(effect)
            case "approval_hide":
                if self.question and self.question["approval"] == effect["approval"]:
                    self.question = None
            case "bar":
                self.bar = (effect["state"], effect["text"])
            case "capture":
                self._capture(effect["on"])
            case "send":
                self.send(effect["track"], effect["payload"])
            case "epoch":
                self.epoch = effect["epoch"]
            case "wake":
                self.after((effect["at_ms"] - self.now()) / 1000, lambda: self.tell({"event": "tick"}))

    # ---- reading controls --------------------------------------------------------------------------

    def _reading(self, check: dict[str, Any]) -> dict[str, Any]:
        def at(x: str, y: str) -> desktop.Control | None:
            return desktop.under(self.state, check[x], check[y])

        control = at("x", "y") if "x" in check else desktop.focused(self.state)
        reading = desktop.read(self.state, control)
        return {**reading, "to": desktop.read(self.state, at("x2", "y2"))} if "x2" in check else reading

    def _look(self, check: dict[str, Any]) -> None:
        reading = self._reading(check)
        self._asked, self._last_reading = check, reading
        self.tell({"event": "target_checked", "id": check["id"], "check": check["check"], **reading})

    def _show_question(self, effect: dict[str, Any]) -> None:
        self.question = effect
        self.after(self.options.watch, lambda: self._watch(effect))
        if self.on_question is not None:
            self.on_question(effect)

    def _watch(self, effect: dict[str, Any]) -> None:
        """If the message changes while the question shows, the core must hear of it."""
        if self.question is not effect or self._asked is None:
            return
        reading = self._reading(self._asked)
        if reading != self._last_reading:
            self._last_reading = reading
            check = self._asked
            self.tell({"event": "target_checked", "id": check["id"], "check": check["check"], **reading})
        self.after(self.options.watch, lambda: self._watch(effect))

    # ---- hands and screen --------------------------------------------------------------------------

    def _touched(self, what: dict[str, Any]) -> None:
        self.trace.add(self.now(), "touch", what)

    def _report(self, event: dict[str, Any]) -> None:
        self.tell(event)

    def change(self, state: State) -> None:
        """The desktop looks different now."""
        if state != self.state:
            self.state = state
            self._show_soon(self.options.show)

    def _capture(self, on: bool) -> None:
        self.capturing = on
        if on:
            self._show_soon(0.0)
        else:
            self._cancel_pictures()

    def _cancel_pictures(self) -> None:
        for timer in (self._picture_timer, self._repeat_timer):
            if timer is not None:
                timer.cancel()
        self._picture_timer = self._repeat_timer = None

    def _show_soon(self, delay: float) -> None:
        if self._held is not None:
            return  # asked for again once the server is ready
        if self._repeat_timer is not None:
            self._repeat_timer.cancel()
            self._repeat_timer = None
        if self._picture_timer is None and self.capturing and not self._closed:
            wait = max(delay, (self._next_picture - self.now()) / 1000)
            self._picture_timer = asyncio.get_running_loop().call_later(wait, self._show)

    def _show(self) -> None:
        self._picture_timer = None
        if not self.capturing or self._closed:
            return
        image = desktop.picture(self.state)
        now = self.now()
        self._next_picture = now + 1010 / self.link.pictures_per_second
        if self.link.send_picture(image, int(now)):
            self.pictures += 1
            self.trace.add(now, "picture", {"frame": self.pictures})
            self.tell({"event": "frame", "frame": self.pictures, "display": 1})
        again = self.options.repeat_picture
        if again is not None and self._picture_timer is None and self.capturing:
            self._repeat_timer = asyncio.get_running_loop().call_later(again, self._show_soon, 0.0)

    # ---- the connection ----------------------------------------------------------------------------

    async def connect(self) -> None:
        """Connects, or connects again with what the server gave to continue."""
        await self.link.connect(self.pictures)
        self._next_picture = 0.0
        self.resumed = None
        self.trace.add(self.now(), "link", {"up": True})
        if self.options.wait_for_ready:
            self._held = []
        resume = {} if self._resume is None else {"resume": self._resume}
        self.tell({"event": "connection", "up": True, **resume})

    def _lost(self) -> None:
        self._held = None
        self._lost_at = self.now()
        self._cancel_pictures()
        self.trace.add(self.now(), "link", {"up": False})
        self.tell({"event": "connection", "up": False})

    def _from_server(self, topic: str, data: Any) -> None:
        if self._closed:
            return
        if topic == "maximus.ready" and isinstance(data, dict):
            # The app keeps this value and never shows it to anything else.
            data = dict(data)
            self._resume = data.pop("resume", None)
            self.resumed = data.get("resumed") is True
            self._let_through()
            if self.options.repeat_words and self.resumed:
                self._say_again()
        names = {"task": "task", "action": "action", "say": "say", "ready": "ready"}
        if name := names.get(topic.removeprefix("maximus.")):
            self.tell({"event": name, "message": data})

    def _say_again(self) -> None:
        for at, words in self._last_words.values():
            if at > self._lost_at - 1000 and words["epoch"] == self.epoch:
                self.send("maximus.words", words)

    def _let_through(self) -> None:
        held, self._held = self._held, None
        if held is None:
            return
        for track, payload in held:
            self.send(track, payload)
        if self.capturing:
            self._show_soon(0.0)

    def send(self, track: str, payload: dict[str, Any]) -> None:
        """Sends a message to the server."""
        if self._held is not None and track != "maximus.hello" and self.link.up:
            self._held.append((track, payload))
            return
        left = self.link.send(track, payload)
        shown = {k: v for k, v in payload.items() if k != "resume"}
        self.trace.add(self.now(), "sent", {"track": track, "payload": shown, "left": left})

    def send_own(self, track: str, **fields: Any) -> None:
        """Sends one of the few messages that the app writes itself. They are not kept while offline."""
        payload = {"v": 1, "epoch": self.epoch, **fields}
        if track == "maximus.words":
            self._last_words[fields["utterance"]] = (self.now(), payload)
        if self.link.up:
            self.send(track, payload)

    def close(self) -> None:
        """Ends everything without telling the core."""
        self._closed = True
        for timer in self._timers:
            timer.cancel()
        self._cancel_pictures()
        self.link.close()
        self.hands.release_all()
        self.core.close()


def is_effect(entry: Entry, name: str) -> bool:
    """Whether an entry is this effect of the core."""
    return entry.kind == "effect" and entry.data["effect"] == name
