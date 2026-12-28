"""Pictures of the screen, the person's pointer, and what "this one" was. All of it in memory only."""

from __future__ import annotations

import itertools
from collections import deque
from dataclasses import dataclass, field, replace

from .controls import Control
from .messages import Pointer, Word
from .rules import plain

POINTING_WORDS = frozenset({"this", "that", "these", "those", "here", "there"})
#: A hand often arrives just after the word begins.
LATE_MS = 150
#: The most lists of names to keep whose pictures have not arrived. The device sends two a second.
KEEP_EARLY = 20


@dataclass(frozen=True)
class Area:
    """A part of the screen that changed with picture ``number``, in thousandths of the picture."""

    x: int
    y: int
    width: int
    height: int
    number: int
    data: bytes = field(default=b"", repr=False, compare=False)  #: Its picture, if the device sent it apart.


@dataclass(frozen=True)
class Frame:
    """One picture. ``at`` is when it was taken, on the device's clock."""

    number: int
    at: int
    display: int
    media_type: str
    data: bytes = field(repr=False)
    areas: tuple[Area, ...] | None = None  #: What changed after picture ``since``, if anybody knows.
    since: int = 0


#: Over how long the pictures that came are counted.
PACE_S = 1.0


class Frames:
    """The last few pictures."""

    def __init__(self, keep: int = 16) -> None:
        self._keep = keep
        self._frames: dict[int, Frame] = {}
        self._came: dict[int, float] = {}
        self._pinned: frozenset[int] = frozenset()
        self._names: dict[int, tuple[Control, ...]] = {}
        self._early: dict[int, tuple[Control, ...]] = {}  # their pictures have not arrived yet
        self.latest: Frame | None = None
        #: How many pictures have arrived, seen or not. Unlike numbers, this never restarts.
        self.arrivals = 0
        #: Which of them ``latest`` was.
        self.seen = 0
        self._forgotten = 0
        self._lately: tuple[float, ...] = ()  #: When the pictures of the last second came.

    def arrive(self) -> int:
        """Counts a picture that has just arrived. :meth:`add` can follow later, once it can be seen."""
        self.arrivals += 1
        return self.arrivals

    def add(self, frame: Frame, arrival: int | None = None, *, now: float = 0.0) -> bool:
        """Takes in a newer picture and forgets the oldest. ``False`` if a newer one was faster."""
        arrival = self.arrive() if arrival is None else arrival
        if arrival <= max(self.seen, self._forgotten):
            return False
        self.seen = arrival
        self._lately = (*(at for at in self._lately if at > now - PACE_S), now)
        self._frames.pop(frame.number, None)
        self._frames[frame.number] = frame
        self.latest = frame
        recent = set(list(self._frames)[-self._keep :])
        self._frames = {n: f for n, f in self._frames.items() if n in recent or n in self._pinned}
        self._came = {n: at for n, at in {**self._came, frame.number: now}.items() if n in self._frames}
        early = {n: names for n, names in self._early.items() if n == frame.number}
        self._early = {n: names for n, names in self._early.items() if n != frame.number}
        others = {n: names for n, names in self._names.items() if n in self._frames and n != frame.number}
        self._names = {**others, **early}
        return True

    def pace(self, now: float) -> int:
        """How many pictures came in the last second."""
        return sum(1 for at in self._lately if now - PACE_S < at <= now)

    def age(self, now: float) -> float | None:
        """How long ago the newest picture came, in seconds. ``None`` without one."""
        came = None if self.latest is None else self._came.get(self.latest.number)
        return None if came is None else now - came

    def name(self, number: int, controls: tuple[Control, ...]) -> bool:
        """Takes in the names of the controls in a picture. ``False`` if that has not arrived yet.

        A picture from an earlier connection may have the same number. It is not in ``_came`` any more.
        """
        if number in self._frames and number in self._came:
            self._names = {number: controls, **self._names}  # the first list counts, as the device sends one
            return True
        kept = dict(list(self._early.items())[-KEEP_EARLY + 1 :])
        self._early = {**kept, number: controls}
        return False

    def after(self, number: int) -> tuple[Frame, ...]:
        """The kept pictures from this one on, in their order. Empty if it is not kept."""
        if number not in self._frames:
            return ()
        return tuple(self._frames[n] for n in sorted(self._frames) if n >= number)

    @property
    def oldest(self) -> int | None:
        """The lowest number that is kept."""
        return min(self._frames, default=None)

    def names(self, number: int) -> tuple[Control, ...] | None:
        """The controls in a picture, if they are known."""
        return self._names.get(number)

    def give_up_names(self, number: int, controls: tuple[Control, ...]) -> None:
        """Forgets this list if its picture has still not arrived."""
        self._early = {n: names for n, names in self._early.items() if n != number or names is not controls}

    def hold(self, count: int) -> None:
        """How many of the last pictures to keep from now on."""
        self._keep = count

    def expire(self, before: float) -> None:
        """Forgets what came before this moment. The newest one stays: it is what the screen shows now."""
        newest = self.latest.number if self.latest is not None else None
        stays = {n for n, at in self._came.items() if at >= before or n in self._pinned or n == newest}
        self._frames = {n: f for n, f in self._frames.items() if n in stays}
        self._names = {n: names for n, names in self._names.items() if n in stays}

    def between(self, start: float, end: float, count: int) -> list[Frame]:
        """At most ``count`` pictures from between two moments, spread evenly. The newest one is left out."""
        came = {n: at for n, at in self._came.items() if start < at < end and self.get(n) is not self.latest}
        found: list[int] = []
        for part in range(1, count + 1):
            moment = start + (end - start) * part / (count + 1)
            shown = max((n for n, at in came.items() if at <= moment), key=came.__getitem__, default=None)
            if shown is not None and shown not in found:
                found.append(shown)
        return [self._frames[n] for n in found if n in self._frames]

    def set_display(self, number: int, display: int) -> None:
        """Corrects which display a picture shows, when that is learned after the picture."""
        found = self._frames.get(number)
        if found is None or found.display == display:
            return
        fixed = replace(found, display=display)
        self._frames = {**self._frames, number: fixed}
        if self.latest is found:
            self.latest = fixed

    def changes(self, start: float, end: float) -> int:
        """How many pictures came between these moments that differ from the one before them."""
        came = sorted((at, n) for n, at in self._came.items() if n in self._frames and at <= end)
        pairs = itertools.pairwise(came)
        return sum(b[0] > start and self._frames[a[1]].data != self._frames[b[1]].data for a, b in pairs)

    def newest_by(self, moment: float) -> Frame | None:
        """The newest picture that had arrived by then, on the clock of the server."""
        came = {n: at for n, at in self._came.items() if at <= moment and n in self._frames}
        return self._frames[max(came, key=came.__getitem__)] if came else None

    def keep_for_check(self, numbers: set[int]) -> None:
        """Keeps these pictures until they are no longer named here."""
        self._pinned = frozenset(numbers)

    def only_for_check(self) -> None:
        """Forgets every picture that has arrived, but for those that a check needs."""
        kept = {n: f for n, f in self._frames.items() if n in self._pinned}
        self.clear()
        self._frames, self._pinned = kept, frozenset(kept)

    def get(self, number: int) -> Frame | None:
        """A picture by number, if it is still kept."""
        return self._frames.get(number)

    def at(self, moment: int, display: int | None = None) -> Frame | None:
        """The picture that was on the screen at a moment."""
        seen = [f for f in self._frames.values() if f.at <= moment and display in (None, f.display)]
        return max(seen, key=lambda f: f.at, default=None)

    def is_forgotten(self, arrival: int | None) -> bool:
        """Whether this picture began to arrive before all were forgotten."""
        return arrival is not None and arrival <= self._forgotten

    def clear(self) -> None:
        """Forgets every picture that has arrived."""
        self._forgotten = self.arrivals
        self._frames, self._came, self._lately = {}, {}, ()
        self._names, self._early = {}, {}
        self._pinned = frozenset()
        self.latest = None


class PointerTrail:
    """Where the person's pointer was in the last while."""

    def __init__(self, keep: int = 1200) -> None:
        self._points: deque[Pointer] = deque(maxlen=keep)

    def add(self, point: Pointer) -> None:
        """Takes in a sample. One that is older than the last is dropped."""
        if not self._points or point.at >= self._points[-1].at:
            self._points.append(point)

    def at(self, moment: int) -> Pointer | None:
        """Where the pointer was at a moment. A resting pointer sends nothing, so older ones count."""
        for point in reversed(self._points):
            if point.at <= moment + LATE_MS:
                return point
        return None

    @property
    def newest(self) -> Pointer | None:
        """Where the pointer was last. It may rest there still."""
        return self._points[-1] if self._points else None

    def clear(self) -> None:
        """Forgets every position."""
        self._points.clear()


class DeviceClock:
    """Tells what the device's clock showed at a moment on ours, from messages that have its time in them.

    Each took some time to arrive. The quickest of the last ones comes closest.
    """

    def __init__(self, keep: int = 200) -> None:
        self._ahead: deque[float] = deque(maxlen=keep)

    def saw(self, at: int, now: float) -> None:
        """A message from ``at`` on the device's clock, in milliseconds, came ``now`` on ours, in seconds."""
        self._ahead.append(now - at / 1000)

    def at(self, moment: float) -> int | None:
        """That moment in milliseconds on the device's clock. ``None`` if no message has come."""
        return max(0, round((moment - min(self._ahead)) * 1000)) if self._ahead else None

    def forget(self) -> None:
        """A new connection may count from another moment."""
        self._ahead.clear()


@dataclass(frozen=True)
class Reference:
    """A pointing word matched to a place in a picture. ``index`` is the word's place in the speech."""

    index: int
    word: str
    frame: int
    x: int
    y: int


def what_was_meant(words: tuple[Word, ...], frames: Frames, trail: PointerTrail) -> list[Reference]:
    """Matches "this", "that", "here" and the like to the moment each word was spoken."""
    found = []
    for index, word in enumerate(words):
        said = plain(word.text)
        if said not in POINTING_WORDS or word.at is None:
            continue
        point = trail.at(word.at)
        frame = frames.at(word.at, point.display) if point else None
        if point and frame:
            found.append(Reference(index, said, frame.number, point.x, point.y))
    return found
