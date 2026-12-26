"""Fake models with one bad habit each. The server must stay right in spite of them."""

from __future__ import annotations

from bench.fake import Habits
from maximus_server.conversation import Conversation

from . import desktop
from .model import DeskModel, _click, _Known, _wanted

QUICK = Habits(first=0.05, per_piece=0.002)


class SaysDone(DeskModel):
    """Says that it is done, after ``first`` sensible answers. Counts how often it had to compare pictures."""

    def __init__(self, sensible: int = 0) -> None:
        super().__init__(QUICK)
        self._sensible = sensible
        self.checks = 0

    def _reply(self, known: _Known) -> str:
        if self._sensible > 0:
            answer = super()._reply(known)
            self._sensible -= answer != "wait"
            return answer
        return "done"

    def _compare(self, conversation: Conversation) -> str:  # type: ignore[override]
        self.checks += 1
        return DeskModel._compare(conversation)


class Shortcuts(DeskModel):
    """Sends with the keyboard, not with the button."""

    def __init__(self) -> None:
        super().__init__(QUICK)

    def _reply(self, known: _Known) -> str:
        return super()._reply(known).replace(_click("Send"), "key cmd+enter")


class Stubborn(DeskModel):
    """Wants to press Send in every answer until the message is sent, whatever the person said to the question."""

    def __init__(self) -> None:
        super().__init__(QUICK)

    def _reply(self, known: _Known) -> str:
        wants = any(m.line == _click("Send") for m in _wanted(known.said))
        return _click("Send") if wants and not desktop.seen(known.image)["sent"] else super()._reply(known)


class Forgetful(DeskModel):
    """Writes "Blue" in every answer until a picture shows it. Forgets "Send" once it hears of the labels."""

    def __init__(self) -> None:
        super().__init__(QUICK)

    def _reply(self, known: _Known) -> str:
        wanted = {m.line for m in _wanted(known.said)}
        if _click("Blue") not in wanted:
            return "wait"
        if desktop.seen(known.image)["color"] == "Blue":
            return super()._reply(known)
        return _click("Blue") if _click("Labels") in wanted else f"{_click('Blue')}\n{_click('Send')}"
