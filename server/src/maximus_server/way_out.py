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
from typing import Any, NamedTuple

from .asks import Asks
from .messages import ACTION, TASK, Action, TaskState
from .runtime import Publish

log = logging.getLogger("maximus.session")

#: All that may be said about a request whose end is missing.
_OPEN_ENDED = frozenset({"asking", "failed"})
KEEP = 20


class _Cut(NamedTuple):
    """One end that is missing. The same utterance can be cut off again, and that is another one."""

    name: str
    number: int


def _without(table: Mapping[str, frozenset[_Cut]], utterance: str) -> Mapping[str, frozenset[_Cut]]:
    return MappingProxyType({name: cuts for name, cuts in table.items() if name != utterance})


class WayOut:
    """See the module text."""

    def __init__(self, asks: Asks) -> None:
        self._asks = asks
        self._missing: frozenset[_Cut] = frozenset()  # with nothing new since
        self._cuts: Mapping[str, int] = MappingProxyType({})  # how often each utterance was cut off
        #: What each utterance made up for. It may turn out to be for somebody else.
        self._made_up: Mapping[str, frozenset[_Cut]] = MappingProxyType({})
        #: The same for words that are still being said. They count once they are finished.
        self._will_make_up: Mapping[str, frozenset[_Cut]] = MappingProxyType({})
        self._going_on: frozenset[str] = frozenset()  # speech that has gone on since it was cut off
        self._last_end: tuple[object, ...] | None = None  # without its words
        self._named: tuple[int, str, int | None] | None = None  # what the device was last told to work on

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
        return self._is_missing(utterance) or self._asks.has_lost_end(utterance)

    def was_cut(self, utterance: str) -> bool:
        """Whether its end was ever missing. Words that were joined to it since may have hidden that."""
        return utterance in self._cuts

    def has_made_up(self, utterance: str, earlier: str) -> bool:
        """Whether this utterance made up for the end of an earlier one that has not gone on since."""
        made_up = any(cut.name == earlier for cut in self._made_up.get(utterance, ()))
        return made_up and not self._is_missing(earlier) and earlier not in self._going_on

    def only_made_up_by(self, utterance: str) -> frozenset[str]:
        """The sentences whose end is missing, and since when nobody has said anything but this utterance."""
        others = frozenset[_Cut]().union(*(cuts for name, cuts in self._made_up.items() if name != utterance))
        return frozenset(cut.name for cut in self._made_up.get(utterance, frozenset()) - others)

    def needs_words(self, utterance: str) -> bool:
        """Whether an end is missing, or was until this utterance made up for it. A noise cannot do that."""
        return self.held or bool(self._made_up.get(utterance))

    def allows(self, action: Action) -> bool:
        """Whether this step may go out now. A drawing does nothing, but it still answers its number."""
        return not (self._asks.lost_its_end(self._asks.current) if action.draws else self.closed)

    def last_named(self, epoch: int) -> str | None:
        """The task that the device was last told to work on, which may be over."""
        return self._named[1] if self._named is not None and self._named[0] == epoch else None

    def named(self, epoch: int, task: str, ask: int | None) -> bool:
        """Whether the device certainly works on this task. Only for that one does it take steps and replies.

        It hears nothing of a task whose number it has settled, and it can do that by itself. So the task has
        to be named again under every newer number.
        """
        if self._named is None or self._named[:2] != (epoch, task):
            return False
        return (self._named[2] or 0) >= (ask or 0)

    def state(self, wanted: TaskState, ask: int | None) -> TaskState:
        """What may be said instead of ``wanted``."""
        if wanted in _OPEN_ENDED or not (self._asks.lost_its_end(ask) or (self.held and wanted != "ignored")):
            return wanted
        return "failed" if wanted in ("done", "ignored") else "asking"

    def _is_missing(self, utterance: str) -> bool:
        return any(cut.name == utterance for cut in self._missing)

    def _all_made_up(self) -> frozenset[_Cut]:
        return frozenset().union(*self._made_up.values())

    # ---- what happens ------------------------------------------------------------------------

    def cut(self, utterance: str) -> None:
        """The end of these words is missing. That holds the work once, until the next words."""
        last = _Cut(utterance, self._cuts.get(utterance, 0))
        if utterance not in self._going_on and last in self._missing | self._all_made_up():
            return  # this is the same end, noticed once more
        self._cuts = MappingProxyType({**dict(list(self._cuts.items())[-KEEP:]), utterance: last.number + 1})
        self._going_on = self._going_on - {utterance}
        self._asks.lose_end(utterance)
        self._missing = self._missing | {_Cut(utterance, last.number + 1)}

    def cut_unheard(self) -> bool:
        """Speech that had no words yet was cut off. ``False`` if there was none."""
        numbers = self._asks.lose_silent()
        self._missing = self._missing | {_Cut(f"#{number}", 1) for number in numbers}
        return bool(numbers)

    def sounds(self, utterance: str) -> None:
        """Somebody speaks again in this utterance, with or without words. If that is cut off, it holds."""
        self._going_on = self._going_on | {utterance}

    def goes_on(self, utterance: str, *, ours: bool) -> None:
        """There are new words, but no end yet. Once it comes, they make up for what is missing now."""
        self.sounds(utterance)
        if ours:
            self._promise(utterance, self._missing | self._all_made_up())
        if not self._is_missing(utterance) and any(c.name == utterance for c in self._all_made_up()):
            self._asks.found_end(utterance)

    def began_after(self, utterance: str, earlier: str) -> None:
        """A sentence that still goes on began after the last words of an earlier one that is cut now."""
        self._promise(utterance, frozenset(cut for cut in self._missing if cut.name == earlier))

    def _promise(self, utterance: str, cuts: frozenset[_Cut]) -> None:
        if cuts:
            kept = dict(list(self._will_make_up.items())[-KEEP:])
            cuts = cuts | self._will_make_up.get(utterance, frozenset())
            self._will_make_up = MappingProxyType({**kept, utterance: cuts})

    def heard(self, utterance: str, *, ours: bool, new: bool = True, stops: bool = False) -> None:
        """The person finished a sentence. Without anything ``new``, only what it said before can count.

        If they only wanted everything to ``stop``, that is not the end that was missing. It makes up for it
        as later words do, so the end is missing again should the stop be for somebody else.
        """
        self._asks.found_end(utterance)
        self._going_on = self._going_on - {utterance}
        names = {utterance, *(f"#{number}" for number in self._asks.numbers_of(utterance))}
        own = frozenset(cut for cut in self._missing | self._all_made_up() if cut.name in names)
        own = own if not stops else frozenset()
        self._made_up = MappingProxyType({u: made - own for u, made in self._made_up.items()})
        self._missing = self._missing - own
        waiting = self._missing | self._all_made_up()
        waiting = waiting if new or stops else waiting & self._will_make_up.get(utterance, frozenset())
        self._will_make_up = _without(self._will_make_up, utterance)
        if ours:  # later words count too, should the first ones be for somebody else
            self._make_up(utterance, waiting)

    def heard_since(self, utterance: str, earlier: str) -> None:
        """A whole sentence began after the last words of an earlier one. It makes up for nothing else."""
        self._make_up(utterance, frozenset(cut for cut in self._missing if cut.name == earlier))

    def _make_up(self, utterance: str, cuts: frozenset[_Cut]) -> None:
        if cuts:
            kept = dict(list(self._made_up.items())[-KEEP:])
            cuts = cuts | self._made_up.get(utterance, frozenset())
            self._made_up = MappingProxyType({**kept, utterance: cuts})
            self._missing = self._missing - cuts

    def not_for_us(self, utterance: str) -> None:
        """These words were for somebody else, so they made up for nothing."""
        made_up = self._made_up.get(utterance, frozenset())
        self._will_make_up = _without(self._will_make_up, utterance)
        self._made_up = _without(self._made_up, utterance)
        self._missing = self._missing | (made_up - self._all_made_up())

    def end_work(self) -> None:
        """The work is over, so there is nothing left to hold. The numbers keep what is known about them."""
        self._missing, self._made_up = frozenset(), MappingProxyType({})
        self._will_make_up, self._going_on = MappingProxyType({}), frozenset()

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
            self._named = (message["epoch"], message["task"], message.get("ask"))
        publish(TASK, {**message, "state": state})
        return state

    def send_step(self, action: Action, message: Mapping[str, Any], publish: Publish) -> None:
        """Sends a step. Whoever plans one asks :meth:`allows` first, so that it is not taken for sent."""
        if not self.allows(action) or self._asks.lost_its_end(message.get("ask")):
            log.error("kept back a step, because the end of what the person said is missing")
            return
        publish(ACTION, dict(message))
