"""What the real server must never do, although the core cannot notice it. A hostile server breaks these on purpose.

If the end of a sentence was lost, the server must not take what it heard for the whole sentence. It may ask, give up or
ignore the words. See "Lost and unsent" in the contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .asks import FINISHED, id_of, is_now
from .rules import Broken
from .trace import Entry, Trace

HALF = "half a sentence is never taken for a whole one"


@dataclass
class _Sentences:
    """Follows which spoken requests the server can know in full."""

    epoch: int = 1
    last: int = 0
    speaking: int | None = None
    #: Requests of which some words were sent, but not the end.
    half: set[int] = field(default_factory=set)
    #: Requests that the server has in full and has not ended. A step may be for one of these, whatever number it has.
    whole: set[int] = field(default_factory=set)
    broken: list[Broken] = field(default_factory=list)

    def follow(self, entry: Entry) -> None:
        """Takes in the next entry."""
        if entry.kind == "event":
            self._event(entry)
        elif entry.kind == "sent" and entry.data["track"] == "maximus.words" and self.speaking is not None:
            if entry.data["payload"]["final"]:
                self.half.discard(self.speaking)
                self.whole.add(self.speaking)
            else:
                self.half.add(self.speaking)
        elif entry.kind == "effect" and entry.data["effect"] == "epoch":
            self.epoch = entry.data["epoch"]
            self.speaking, self.half, self.whole = None, set(), set()

    def _event(self, entry: Entry) -> None:
        event = entry.data
        match event["event"]:
            case "speech" if event["state"] == "started":
                self.last += 1
                self.speaking = self.last
            case "speech" if event["state"] == "ended":
                self.speaking = None
            case "typed" if event["text"].strip():
                self.last += 1
                self.whole.add(self.last)
            case "resume":
                self.last += 1
            case "action" | "task" if is_now(event["message"], self.epoch):
                self._check(event["event"], event["message"], entry.number)

    def _check(self, what: str, message: dict[str, Any], number: int) -> None:
        ask, state = message.get("ask"), message.get("state")
        if type(ask) is not int:
            return
        if ask in self.half and not any(n < ask for n in self.whole):
            self._judge(what, message, number)
        if what == "task" and state in FINISHED:
            self.whole = {n for n in self.whole if n > ask}
        elif what == "task" and state == "ignored":
            self.whole.discard(ask)

    def _judge(self, what: str, message: dict[str, Any], number: int) -> None:
        if what == "action" and message.get("from_partial") is not True:
            self.broken.append(Broken(HALF, f"step {id_of(message)} for {message['ask']}", number))
        if what == "task" and message.get("state") == "done":
            self.broken.append(Broken(HALF, f"done for {message['ask']}", number))


def check(trace: Trace) -> list[Broken]:
    """Every rule that the server broke in a finished run."""
    sentences = _Sentences()
    for entry in list(trace):
        sentences.follow(entry)
    return sentences.broken
