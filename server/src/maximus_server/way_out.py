"""The last gate: every step and every task message passes here, just before it is sent.

It knows two things: which numbered requests lost the end of their words, and whether the work is held.
Nothing else decides about that, and no other module sends these messages, so a new path cannot forget it.

A sentence that was cut off may have gone on with "but do not", in whatever way it was cut: a lost
connection, a gap in the sound, a long silence, an end without words. For its number, only a question or a
failure is sent. No input step goes out at all, also not for earlier work, until the person says something
new. An update without words is nothing new, and neither is talk with somebody else.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from .asks import Asks
from .messages import ACTION, TASK, Action, TaskState
from .runtime import Publish

log = logging.getLogger("maximus.session")

#: All that may be said about a request whose end is missing.
_OPEN_ENDED = frozenset({"asking", "failed"})
KEEP = 20


class WayOut:
    """See the module text."""

    def __init__(self, asks: Asks) -> None:
        self._asks = asks
        self._missing: frozenset[str] = frozenset()  # speech whose end is missing, with nothing new since
        #: What each utterance made up for. It may turn out to be for somebody else.
        self._made_up: Mapping[str, frozenset[str]] = MappingProxyType({})
        self._last_end: tuple[object, ...] | None = None  # without its words
        self._named: tuple[int, str] | None = None  # the epoch and the task that the device works on

    # ---- what it knows -----------------------------------------------------------------------

    @property
    def held(self) -> bool:
        """Whether the work waits for the person's next words."""
        return bool(self._missing)

    @property
    def closed(self) -> bool:
        """Whether no input step may go out now, and the work may not end as done."""
        return self.held or self._asks.lost_its_end(self._asks.current)

    @property
    def waits(self) -> bool:
        """Whether there is nothing to ask the model. It reads later words first."""
        return self.held or (self.closed and not self._asks.may_be_newer(self._asks.current))

    def misses(self, utterance: str) -> bool:
        """Whether the end of this utterance is missing."""
        return utterance in self._missing or self._asks.has_lost_end(utterance)

    def allows(self, action: Action) -> bool:
        """Whether this step may go out now. A drawing does nothing, but it still answers its number."""
        return not (self._asks.lost_its_end(self._asks.current) if action.draws else self.closed)

    def named(self, epoch: int) -> str | None:
        """The task that the device was last told to work on. Only for that one does it show a reply."""
        return self._named[1] if self._named is not None and self._named[0] == epoch else None

    def state(self, wanted: TaskState, ask: int | None) -> TaskState:
        """What may be said instead of ``wanted``."""
        if wanted in _OPEN_ENDED or not (self._asks.lost_its_end(ask) or (self.held and wanted != "ignored")):
            return wanted
        return "failed" if wanted in ("done", "ignored") else "asking"

    def _all_made_up(self) -> frozenset[str]:
        return frozenset().union(*self._made_up.values())

    # ---- what happens ------------------------------------------------------------------------

    def cut(self, utterance: str) -> None:
        """The end of these words is missing. That holds the work once, until the next words."""
        if utterance in self._all_made_up():
            return
        self._asks.lose_end(utterance)
        self._missing = self._missing | {utterance}

    def cut_unheard(self) -> bool:
        """Speech that had no words yet was cut off. ``False`` if there was none."""
        numbers = self._asks.lose_silent()
        self._missing = self._missing | {f"#{number}" for number in numbers}
        return bool(numbers)

    def heard(self, utterance: str, *, ours: bool) -> None:
        """The person said something new in this utterance, or ended it."""
        self._asks.found_end(utterance)
        whole = {utterance, *(f"#{number}" for number in self._asks.numbers_of(utterance))}
        self._made_up = MappingProxyType({u: made - whole for u, made in self._made_up.items()})
        self._missing = self._missing - whole
        waiting = self._missing | self._all_made_up()
        if ours and waiting:  # later words count too, should the first ones be for somebody else
            kept = dict(list(self._made_up.items())[-KEEP:])
            self._made_up = MappingProxyType({**kept, utterance: waiting - whole})
            self._missing = frozenset()

    def not_for_us(self, utterance: str) -> None:
        """These words were for somebody else, so they made up for nothing."""
        made_up = self._made_up.get(utterance, frozenset())
        self._made_up = MappingProxyType({u: m for u, m in self._made_up.items() if u != utterance})
        self._missing = self._missing | (made_up - self._all_made_up())

    def end_work(self) -> None:
        """The work is over, so there is nothing left to hold. The numbers keep what is known about them."""
        self._missing, self._made_up = frozenset(), MappingProxyType({})

    # ---- the only place that sends -----------------------------------------------------------

    def send_task(self, message: Mapping[str, Any], publish: Publish) -> TaskState:
        """Sends a task message, and returns the state that it was sent with.

        An end that was already sent stays what it was, when a new connection needs to hear it again.
        """
        wanted: TaskState = message["state"]
        end = (message["epoch"], message["task"], message["rev"], message.get("ask"), wanted)
        if end == self._last_end:
            publish(TASK, dict(message))
            return wanted
        state = self.state(wanted, message.get("ask"))
        if state in ("done", "failed"):
            self._last_end = (*end[:-1], state)
        if state in ("working", "asking"):
            self._named = (message["epoch"], message["task"])
        publish(TASK, {**message, "state": state})
        return state

    def send_step(self, action: Action, message: Mapping[str, Any], publish: Publish) -> None:
        """Sends a step. Whoever plans one asks :meth:`allows` first, so that it is not taken for sent."""
        if not self.allows(action) or self._asks.lost_its_end(message.get("ask")):
            log.error("kept back a step, because the end of what the person said is missing")
            return
        publish(ACTION, dict(message))
