"""Which requests are settled, by the words of the contract. A part of the rules in :mod:`maximus_e2e.rules`."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

#: Something ran out when the core has heard of a time this many milliseconds later.
SLACK = 20.0
#: The core counts whole milliseconds, so it may be this much ahead.
EARLY = 3.0
FINISHED = ("done", "failed")
STATES = ("listening", "working", "asking", *FINISHED, "ignored")
MAX_ID = 128

SETTLED_ASK = "no step after its request is settled"
TASK_OVER = "no step after its task has ended"
CORRECTED = "nothing from before a correction"


def id_of(message: Any, key: str = "id") -> str | None:
    """The id of an action or the name of a task, if it can be used."""
    name = message.get(key) if isinstance(message, dict) else None
    return name if isinstance(name, str) and 0 < len(name) <= MAX_ID else None


def is_version_1(message: dict[str, Any]) -> bool:
    """In Python ``True`` equals 1, but it is not a number here."""
    given = message.get("v")
    return type(given) is int and given == 1


def is_now(message: Any, epoch: int) -> bool:
    """Whether a message has this ``epoch``."""
    given = message.get("epoch") if isinstance(message, dict) else None
    return type(given) is int and given == epoch


@dataclass
class _Ask:
    """One request that is not settled."""

    due: float | None  # until when it may wait for an answer. None while it is being spoken
    alone_since: float  # since when it waits for a connection
    whole: bool  # the present connection, or the next one, carries all of it
    answered: bool = False
    #: The newest end that came for a later request while the person was still speaking this one.
    spared_by: int = 0


@dataclass
class Asks:
    """Follows the requests and the current task. Every time is in milliseconds."""

    settings: dict[str, Any]
    unsettled: dict[int, _Ask] = field(default_factory=dict)
    last: int = 0
    up: bool = False
    spoken: int | None = None  # the request that the person is speaking
    ending: int | None = None  # a ``done`` or ``failed`` that waits until the person has finished speaking
    #: A request whose steps so far have just ended, although it goes on. Only until the next event.
    cut: int | None = None
    # the current task
    task: str | None = None
    task_ask: int = 0
    rev: int = 0
    replaced: set[str] = field(default_factory=set)
    answered_to: int = 0  # the newest request that got an answer, other than ``listening`` or ``ignored``
    #: How long the server has given no sign of life. See :attr:`counts`.
    silent: float = 0.0
    #: A request closed after a silence, and the server has not answered any since.
    unreachable: bool = False
    #: Spoken requests that began while the server was unreachable, and that it has not taken up yet.
    dark: set[int] = field(default_factory=set)
    _clock: float = 0.0

    def _wait(self) -> float:
        return float(self.settings.get("request_wait_ms", 10_000))

    def _idle(self) -> float:
        return float(self.settings.get("request_idle_ms", 60_000))

    @property
    def open(self) -> bool:
        """Whether the request is open."""
        return bool(self.unsettled) or self.spoken is not None

    @property
    def bound(self) -> float:
        """The longest silence after which the screen may still be on, whatever else happens."""
        return self._idle() + self._wait()

    # ---- time --------------------------------------------------------------------------------------

    @property
    def may_show(self) -> bool:
        """Whether the screen may be on."""
        return self.up and bool(self._open_numbers() - self.dark)

    def _open_numbers(self) -> set[int]:
        """Every request that keeps the whole open, also one that is settled while the person still speaks it."""
        return set(self.unsettled) | ({self.spoken} if self.spoken is not None else set())

    def counts(self, shown: bool) -> bool:
        """Whether the silence grows: while the screen is on, and for words that a reachable server leaves open."""
        return self.up and (shown or (self.open and not self.unreachable and not self.may_show))

    def light(self, ask: int) -> None:
        """The server takes up this request, so that it and every earlier one may show the screen."""
        self.dark = {n for n in self.dark if n > ask}

    def pass_time(self, at: float, *, shown: bool) -> None:
        """Time goes by until the next event. Nothing that the person does stops this clock while it counts."""
        self.cut = None
        if self.counts(shown):
            self.silent += at - self._clock
        self._clock = at

    def run_out(self, at: float) -> None:
        """Settles what has waited too long. The core has been told of the time ``at``."""
        if not self.up:
            return
        silent = self.silent > self._idle() + SLACK
        self._settle(
            n
            for n, ask in self.unsettled.items()
            if ask.due is not None and at > ask.due + SLACK and (silent or not ask.answered)
        )
        if self.silent > self.bound + SLACK:
            self.settle_all()
        self._note_silence()

    def _note_silence(self) -> None:
        """A request that closes after a long silence leaves the server unreachable."""
        if self.up and not self.open and self.silent > self._idle() + SLACK:
            self.unreachable = True

    def went_dark(self) -> None:
        """The core has turned the screen off. If that is because of the silence, words alone do not turn it on."""
        if self.up and self.silent >= self._idle() - EARLY and not self._open_numbers() & self.dark:
            self.unreachable = True

    def _over(self, at: float) -> bool:
        """Whether the silence has ended every request by now, although the core hears of the time only now."""
        waited = all(ask.due is not None and at >= ask.due for ask in self.unsettled.values())
        return self.silent >= self.bound or (self.silent >= self._idle() and waited)

    # ---- the person --------------------------------------------------------------------------------

    def begin(self, at: float, *, dark: bool, spoken: bool = False, typed: bool = False) -> None:
        """New speech, typed words or Resume. ``dark`` says that the core has turned the screen off."""
        if spoken and self.spoken is not None:
            self.stop_speaking(at)
        # When it ran out just now, the core closes it and opens the next one in one go. The screen then stays on.
        if not spoken and (dark or self._over(at)):
            self.silent = 0.0
        self.last += 1
        due = None if spoken else at + self._wait()
        self.unsettled[self.last] = _Ask(due, at, self.up or typed)
        if spoken:
            self.spoken = self.last
            if self.unreachable:
                self.dark.add(self.last)

    def stop_speaking(self, at: float) -> None:
        """The sentence is over."""
        number, self.spoken = self.spoken or 0, None
        if number in self.unsettled:
            self.unsettled[number].due = at + self._wait()
        if self.ending is not None:
            self._end(self.ending)
        self._note_silence()

    def settle_all(self) -> None:
        """Stop, silence, or a server that remembers nothing. Words that are being spoken no longer count."""
        self._settle(list(self.unsettled))
        self.spoken = None

    def stop(self) -> None:
        """Nothing from before counts any more."""
        self.settle_all()
        self.task, self.ending, self.replaced = None, None, set()

    # ---- the connection ----------------------------------------------------------------------------

    def connection(self, up: bool, at: float) -> None:
        """The connection went or came. It is not a sign of life."""
        self.up = up
        if not up:
            for ask in self.unsettled.values():
                ask.whole, ask.alone_since = False, at
            return
        self._lose(n for n, ask in self.unsettled.items() if at - ask.alone_since > self._idle() + SLACK)
        for ask in self.unsettled.values():
            ask.due = None if ask.due is None else max(ask.due, at + self._wait())

    def forgotten(self) -> None:
        """The server kept nothing."""
        self._lose(n for n, ask in self.unsettled.items() if not ask.whole)
        if self.task is not None:
            self.replaced.add(self.task)
        self.task, self.ending = None, None

    def _lose(self, numbers: Iterable[int]) -> None:
        lost = list(numbers)
        self._settle(lost)
        if self.spoken in lost:
            self.spoken = None

    # ---- the server --------------------------------------------------------------------------------

    def sign_of_life(self) -> None:
        """The server said something that counts."""
        self.silent, self.unreachable = 0.0, False

    def answer(self, ask: int) -> None:
        """The server works on this request, and so on every earlier one."""
        self.answered_to = max(self.answered_to, ask)
        for number, waiting in self.unsettled.items():
            waiting.answered = waiting.answered or number <= ask

    def news(self, message: Any, epoch: int) -> None:
        """A ``maximus.task`` message."""
        if not is_now(message, epoch) or not is_version_1(message) or not self.up:
            return
        name, rev, state, ask = id_of(message, "task"), message.get("rev"), message.get("state"), message.get("ask")
        if name is None or state not in STATES or type(ask) is not int or type(rev) is not int or not 0 <= rev < 2**64:
            return
        old = name == self.task and rev < self.rev
        if ask not in self.unsettled:
            if state in FINISHED and 0 < ask <= self.last and name == self.task and not old:
                self._finished(ask)  # it only takes away
            return
        self.sign_of_life()
        if state not in FINISHED and state != "ignored":
            self.light(ask)
        if state == "listening":
            return
        if state == "ignored":
            self._settle([ask])  # it says nothing about an earlier one
            return
        self.answer(ask)
        if state in FINISHED and not old:
            self.raise_rev(name, rev)
            self._finished(ask)
        elif state not in FINISHED and not old:
            self._goes_on(name, rev, ask)

    def _goes_on(self, name: str, rev: int, ask: int) -> None:
        if name != self.task:
            if name in self.replaced or (self.task_ask in self.unsettled and self.task and ask < self.task_ask):
                return
            if self.task is not None:
                self.replaced.add(self.task)
            self.task, self.rev, self.ending = name, rev, None
        self.task_ask = ask
        self.raise_rev(name, rev)

    def raise_rev(self, name: str, rev: int) -> None:
        """A correction ends the older steps, and an end that waited no longer counts."""
        if name == self.task and rev > self.rev:
            self.rev, self.ending = rev, None

    def _finished(self, ask: int) -> None:
        if self.spoken == ask:
            self.ending = ask
            return
        speaking = self.unsettled.get(self.spoken or 0)
        if speaking is not None and self.spoken is not None and speaking.spared_by < ask > self.spoken:
            speaking.spared_by, speaking.answered = ask, False
            self.cut = self.spoken
        self._settle(n for n in list(self.unsettled) if n != self.spoken and self._reaches(ask, n))

    def _reaches(self, ask: int, number: int) -> bool:
        """Whether the end of ``ask`` settles this request, if the person has finished it."""
        return number == ask or (number < ask and self.unsettled[number].spared_by < ask)

    def _end(self, ask: int) -> None:
        self.ending = None
        self._settle([n for n in self.unsettled if self._reaches(ask, n)])

    def _settle(self, numbers: Iterable[int]) -> None:
        for number in list(numbers):
            self.unsettled.pop(number, None)

    # ---- steps -------------------------------------------------------------------------------------

    def why_over(self, step: dict[str, Any]) -> str:
        """The rule that a step breaks if it goes on, or nothing."""
        ask, rev = step.get("ask"), step.get("rev")
        if type(ask) is not int or ask not in self.unsettled:
            return SETTLED_ASK
        # An action with a higher `rev` ends the wait itself, once the core has taken it in.
        waits = self.ending is not None and ask <= self.ending and not (type(rev) is int and rev > self.rev)
        if step.get("task") != self.task or waits or ask == self.cut:
            return TASK_OVER
        return CORRECTED if type(rev) is int and rev < self.rev else ""
