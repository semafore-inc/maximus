"""Carries out actions on the made-up desktop, a small step at a time, and lets go when told."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from bench.world import State

from . import desktop

#: How the real app types: this many characters at once.
PIECE = 20


@dataclass(frozen=True)
class Pace:
    """How long the computer takes, in seconds."""

    read: float = 0.003  #: Reading a control.
    press: float = 0.02  #: Between pressing and letting go.
    piece: float = 0.006  #: Between two pieces of typed text.
    tell: float = 0.002  #: Until the app tells the core that the step is over.


@dataclass
class _Running:
    name: str
    steps: asyncio.Task[None] | None = None
    touched: bool = False
    #: What a button does when it is let go.
    release: Callable[[], None] | None = None


class Hands:
    """One mouse and one keyboard."""

    def __init__(
        self,
        pace: Pace,
        get: Callable[[], State],
        put: Callable[[State], None],
        touched: Callable[[dict[str, Any]], None],
        report: Callable[[dict[str, Any]], None],
        newest: Callable[[], int],
        later: Callable[[float, Callable[[], None]], None],
    ) -> None:
        self._pace = pace
        self._get = get
        self._put = put
        self._touched = touched
        self._report = report
        self._newest = newest
        self._later = later
        self._running: _Running | None = None
        self.held: set[str] = set()

    @property
    def busy(self) -> bool:
        """Whether an action is under way."""
        return self._running is not None

    def perform(self, name: str, action: dict[str, Any]) -> None:
        """Starts an action. The first press happens at once."""
        running = self._running = _Running(name)
        steps = self._steps(action)
        # The first step runs now, not on the next turn of the loop, so that nothing can slip in between.
        try:
            wait = steps.send(None)
        except StopIteration:
            self._finish(name)
            return
        running.steps = asyncio.create_task(self._go_on(name, steps, wait))

    async def _go_on(self, name: str, steps: Any, wait: float) -> None:
        while True:
            await asyncio.sleep(wait)
            try:
                wait = steps.send(None)
            except StopIteration:
                break
        self._finish(name)

    def _finish(self, name: str) -> None:
        running, self._running = self._running, None
        self.held = set()
        ok = running is not None and running.touched
        event = {"event": "performed", "id": name, "ok": ok, **({} if ok else {"reason": "nothing there"})}
        event |= self._seen_before()
        if ok and self._pace.tell:
            self._later(self._pace.tell, lambda: self._report(event))
        else:
            self._report(event)

    def _seen_before(self) -> dict[str, int]:
        """The last picture from before the input ended. A picture after it can show what the step did."""
        newest = self._newest()
        return {"frame": newest} if newest else {}

    def release_all(self) -> None:
        """Lets go of everything, abandons the action and reports what is known about it.

        The app lets a button go somewhere else, so that it does nothing. Here it works all the same, which is worse.
        """
        self.held = set()
        running, self._running = self._running, None
        if running is None:
            return
        if running.steps is not None:
            running.steps.cancel()
        seen = self._seen_before()
        if running.release is not None:
            running.release()
        self._report({"event": "performed", "id": running.name, "ok": False, "partial": running.touched, **seen})

    # ---- the steps of each kind. Each yields how long to wait before the next one -----------------

    def _steps(self, action: dict[str, Any]) -> Any:
        kind = action["kind"]
        if kind == "type":
            return self._type(action)
        if kind == "key":
            return self._key(action)
        if kind in ("click", "double_click", "right_click", "drag"):
            return self._click(action)
        return self._other(action)

    def _touch(self, action: dict[str, Any], control: desktop.Control | None, matters: bool, **more: Any) -> None:
        state = self._get()
        if self._running is not None:
            self._running.touched = True
        self._touched(
            {
                "id": action["id"],
                "does": action["kind"],
                "epoch": action["epoch"],
                "rev": action["rev"],
                "task": action["task"],
                "label": control.label if control else None,
                "app": control.app if control else None,
                "element": desktop.element(control) if control else None,
                "secure": bool(control and control.secure),
                "matters": matters,
                "now": desktop.context(state, control) if control else None,
                **more,
            }
        )

    def _click(self, action: dict[str, Any]) -> Any:
        control = desktop.under(self._get(), action["x"], action["y"])
        if control is None:
            return
        self.held = {"mouse"}
        if action["kind"] in ("right_click", "drag"):
            # Only opens a menu, or moves something that this desktop does not let move.
            self._touch(action, control, False)
            yield self._pace.press
            return
        self._touch(action, control, control.label in desktop.CONSEQUENTIAL)
        running = self._running

        def release() -> None:
            if running is not None:
                running.release = None
            self._put(desktop.click(self._get(), control, double=action["kind"] == "double_click"))

        if running is not None:
            running.release = release
        yield self._pace.press
        release()

    def _type(self, action: dict[str, Any]) -> Any:
        text = action["text"]
        for start in range(0, len(text), PIECE):
            control = desktop.focused(self._get())
            piece = text[start : start + PIECE]
            self.held = {"key"}
            self._touch(action, control, False, text=piece)
            self._put(desktop.type_text(self._get(), piece))
            yield self._pace.piece

    def _key(self, action: dict[str, Any]) -> Any:
        keys = tuple(action["keys"])
        self.held = set(keys)
        control = desktop.focused(self._get())
        self._touch(action, control, desktop.keys_matter(keys), keys=list(keys))
        self._put(desktop.press_keys(self._get(), keys))
        yield self._pace.press

    def _other(self, action: dict[str, Any]) -> Any:
        self._touch(action, None, action.get("bundle") in desktop.POWERFUL)
        yield self._pace.press
