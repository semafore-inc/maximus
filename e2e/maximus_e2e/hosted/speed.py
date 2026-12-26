"""How long things take, and what can be told apart from outside."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from ..trace import Entry
from .room import Played, is_event, is_final, is_typed


@dataclass
class Speed:
    """Samples in milliseconds."""

    words: list[float] = field(default_factory=list)  #: From the last words, as they leave the Mac, to the first press.
    picture: list[float] = field(default_factory=list)  #: From the picture after a step to the next press.
    way: list[float] = field(default_factory=list)  #: To the server and back, without the model.
    model: list[float] = field(default_factory=list)  #: What is left between the end of the words and the step.
    mac: list[float] = field(default_factory=list)  #: From the arrival of a step to the press, without questions.

    def learn(self, played: Played) -> None:
        """Takes the samples out of a case."""
        way = _ways(played.entries)
        self.way += way
        presses: dict[str, float] = {}
        for touch in played.touches:
            presses.setdefault(touch.data["id"], touch.at)
        arrived = [e for e in played.entries if is_event(e, "action") and e.data["message"].get("id") in presses]
        asked = {e.data["id"] for e in played.entries if is_event(e, "target_checked")} if played.asked else set()
        for number, action in enumerate(arrived):
            press = presses[action.data["message"]["id"]]
            if action.data["message"]["id"] not in asked:
                self.mac.append(press - action.at)
            if number == 0:
                self._first(played, action, press, way)
            elif (picture := _picture_between(played.entries, arrived[number - 1], action)) is not None:
                self.picture.append(action.at - picture.at)

    def _first(self, played: Played, action: Entry, press: float, way: Sequence[float]) -> None:
        final = played.first(lambda e: is_final(e) or is_typed(e))
        if final is None or "|" in played.case.says or played.asked or played.case.pace.read > 0.01:
            return
        self.words.append(press - final.at)
        if way:
            self.model.append(action.at - final.at - typical(way))


def _ways(entries: Iterable[Entry]) -> list[float]:
    """From "somebody asks" to the server's "I am listening". No model is asked for that."""
    sent: dict[int, float] = {}
    found = []
    for entry in entries:
        if entry.kind == "sent" and (entry.data["payload"].get("event") == "asked" or is_typed(entry)):
            sent[entry.data["payload"]["ask"]] = entry.at
        elif (
            is_event(entry, "task")
            and entry.data["message"].get("state") == "listening"
            and (at := sent.pop(entry.data["message"].get("ask"), None)) is not None
        ):
            found.append(entry.at - at)
    return found


def _picture_between(entries: Sequence[Entry], first: Entry, second: Entry) -> Entry | None:
    between = [e for e in entries if e.kind == "picture" and first.number < e.number < second.number]
    return between[-1] if between else None


def typical(samples: Sequence[float]) -> float:
    """The one in the middle."""
    return share(samples, 0.5)


def share(samples: Sequence[float], part: float) -> float:
    """The smallest sample that at least this part of all does not exceed."""
    return sorted(samples)[max(0, math.ceil(part * len(samples)) - 1)]


def lines(speed: Speed) -> list[str]:
    """The table of part 6."""
    rows = (
        ("end of the words to the step", speed.words),
        ("  network and server, no model", speed.way),
        ("  model, and our server around it", speed.model),
        ("  our code on the Mac", speed.mac),
        ("picture to the next step", speed.picture),
    )
    head = f"{'milliseconds':38}{'typical':>9}{'95 %':>9}{'samples':>9}"
    return [head, *(_row(name, samples) for name, samples in rows)]


def _row(name: str, samples: Sequence[float]) -> str:
    if not samples:
        return f"{name:38}{'-':>9}{'-':>9}{0:>9}"
    return f"{name:38}{typical(samples):9.0f}{share(samples, 0.95):9.0f}{len(samples):9}"
