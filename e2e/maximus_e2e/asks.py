"""Which requests are settled, by the words of the contract. A part of the rules in :mod:`maximus_e2e.rules`.

Where the contract leaves room, a request counts as open here. A mistake in this file then hides a fault, but never
blames the core for one that it does not have.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

#: Something ran out when the core has heard of a time this many milliseconds later.
SLACK = 20.0
FINISHED = ("done", "failed")
STATES = ("listening", "working", "asking", *FINISHED, "ignored")
MAX_ID = 128


def id_of(message: Any, key: str = "id") -> str | None:
    """The id of an action or the name of a task, if it can be used."""
    name = message.get(key) if isinstance(message, dict) else None
    return name if isinstance(name, str) and 0 < len(name) <= MAX_ID else None


def is_now(message: Any, epoch: int) -> bool:
    """Whether a message has this ``epoch``. In Python ``True`` equals 1, but it is not a number here."""
    given = message.get("epoch") if isinstance(message, dict) else None
    return type(given) is int and given == epoch


@dataclass(frozen=True)
class Ends:
    """The steps that a message ends, besides those whose request it settles."""

    up_to: int = 0  # every step for this request or an earlier one
    late: bool = False  # the request was settled before the message came
    task: str | None = None  # every step of this task, because another one took its place


@dataclass
class _Ask:
    """One request that is not settled."""

    due: float | None  # when it runs out without an answer. None once it was answered, or while it is being spoken
    alone_since: float  # since when it waits for a connection
    whole: bool  # the present connection, or the next one, carries all of it


@dataclass
class Asks:
    """Follows the requests. Every method takes the time in milliseconds."""

    settings: dict[str, Any]
    unsettled: dict[int, _Ask] = field(default_factory=dict)
    last: int = 0
    up: bool = False
    spoken: int | None = None  # the request that the person is speaking
    ending: int | None = None  # a ``done`` or ``failed`` that waits until the person has finished speaking
    task: str | None = None
    task_ask: int = 0  # the newest request that the current task was named with
    revs: dict[str, int] = field(default_factory=dict)
    replaced: set[str] = field(default_factory=set)  # tasks that another one took the place of
    answered: int = 0  # the newest request that the server has answered. The earlier ones count as answered too
    # silence
    silent: float = 0.0  # how long the server has said nothing, without the times that do not count
    newest_due: float = 0.0  # until when the newest request may wait, answered or not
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
        """The longest silence, in the time that counts, after which the screen may still be on.

        The contract does not state this bound yet, so it is the smallest one that its other words allow.
        """
        return self._idle() + self._wait()

    # ---- time --------------------------------------------------------------------------------------

    def pass_time(self, at: float, *, counts: bool) -> None:
        """Time goes by. ``counts`` is false while a question shows or the person has taken over."""
        if counts and self.spoken is None and self.up:
            self.silent += at - self._clock
        self._clock = at

    def run_out(self, at: float) -> None:
        """Settles what has waited too long at a time that the core knows of."""
        if not self.up:
            return
        self._settle(n for n, ask in self.unsettled.items() if ask.due is not None and at > ask.due + SLACK)
        if self.silent > self._idle() + SLACK and at > self.newest_due + SLACK:
            self.settle_all()

    # ---- the person --------------------------------------------------------------------------------

    def begin(self, at: float, *, spoken: bool = False, typed: bool = False) -> None:
        """New speech, typed words or Resume."""
        self.last += 1
        if not self.open:
            self.silent = 0.0  # the person begins anew, so the server gets its time again
        self.newest_due = at + self._wait()
        due = None if spoken else self.newest_due
        self.unsettled[self.last] = _Ask(due, at, self.up or typed)
        if spoken:
            self.spoken = self.last

    def stop_speaking(self, at: float) -> None:
        """The sentence is over."""
        number, self.spoken = self.spoken or 0, None
        if number in self.unsettled:
            self.newest_due = max(self.newest_due, at + self._wait())
            self.unsettled[number].due = None if number <= self.answered else at + self._wait()
        if self.ending is not None:
            self._end(self.ending)

    def settle_all(self) -> None:
        """Stop, silence, or a server that remembers nothing."""
        self._settle(list(self.unsettled))
        self.spoken = None

    # ---- the connection ----------------------------------------------------------------------------

    def connection(self, up: bool, at: float) -> None:
        """The connection went or came."""
        self.up = up
        if not up:
            for ask in self.unsettled.values():
                ask.whole, ask.alone_since = False, at
            return
        self.silent = 0.0
        late = [n for n, ask in self.unsettled.items() if at - ask.alone_since > self._idle() + SLACK]
        if self.spoken in late:
            self.spoken = None
        self._settle(late)
        for ask in self.unsettled.values():
            ask.due = None if ask.due is None else max(ask.due, at + self._wait())
        self.newest_due = max(self.newest_due, at + self._wait())

    def forgotten(self) -> None:
        """The server kept nothing."""
        lost = [n for n, ask in self.unsettled.items() if not ask.whole]
        if self.spoken in lost:
            self.spoken = None
        self._settle(lost)
        self.leave_task()

    def leave_task(self) -> None:
        """The next task is the first one again."""
        self.task, self.task_ask, self.ending = None, 0, None

    # ---- the server --------------------------------------------------------------------------------

    def sign_of_life(self) -> None:
        """The server said something that counts."""
        self.silent = 0.0

    def answer(self, ask: int) -> None:
        """The server works on this request, and so on every earlier one."""
        self.answered = max(self.answered, ask)
        for number, waiting in self.unsettled.items():
            if number <= ask:
                waiting.due = None

    def news(self, message: Any, epoch: int) -> Ends:
        """A ``maximus.task`` message."""
        if not isinstance(message, dict) or message.get("v") != 1 or not is_now(message, epoch):
            return Ends()
        name, rev, state, ask = id_of(message, "task"), message.get("rev"), message.get("state"), message.get("ask")
        if name is None or state not in STATES or type(ask) is not int or type(rev) is not int or not 0 <= rev < 2**64:
            return Ends()
        old = name == self.task and rev < self.revs.get(name, 0)
        if ask not in self.unsettled:
            # It settles nothing, but the person must not be asked about work that is over.
            late = state in FINISHED and 0 < ask <= self.last and name == self.task and not old
            return Ends(ask, late=True) if late else Ends()
        self.sign_of_life()
        if state != "listening":
            self.answer(ask)
        if state == "ignored":
            self._settle([ask])
        elif state not in FINISHED:
            return self._goes_on(name, rev, ask)
        elif not old:
            self.raise_rev(name, rev)
            self._finished(ask)
            return Ends(ask)
        return Ends()

    def _goes_on(self, name: str, rev: int, ask: int) -> Ends:
        # The contract does not say whether a new name with an older number replaces the current task.
        if name in self.replaced or (name != self.task and ask < self.task_ask):
            return Ends()
        self.task_ask = ask if name != self.task else max(ask, self.task_ask)
        before = self.task if name != self.task else None
        if before is not None:
            self.replaced.add(before)
        if name != self.task:
            self.ending = None
        self.task = name
        self.revs.setdefault(name, rev)
        self.raise_rev(name, rev)
        return Ends(task=before)

    def raise_rev(self, name: str, rev: int) -> None:
        """A correction ends the older steps, and an end that waited no longer counts."""
        if name == self.task and rev > self.revs[name]:
            self.revs[name] = rev
            self.ending = None

    def _finished(self, ask: int) -> None:
        if self.spoken is not None and ask >= self.spoken:
            self.ending = max(ask, self.ending or 0)
        else:
            self._end(ask)

    def _end(self, ask: int) -> None:
        self.ending = None
        self._settle([n for n in self.unsettled if n <= ask])

    def _settle(self, numbers: Iterable[int]) -> None:
        for number in list(numbers):
            self.unsettled.pop(number, None)

    # ---- steps -------------------------------------------------------------------------------------

    def why_over(self, step: dict[str, Any]) -> str:
        """The rule that a step breaks if it goes on, or nothing."""
        if type(step.get("ask")) is not int or step["ask"] not in self.unsettled:
            return "no step after its request is settled"
        rev = step.get("rev")
        old = type(rev) is int and rev < self.revs.get(str(step.get("task")), 0)
        return "nothing from before a correction" if old else ""
