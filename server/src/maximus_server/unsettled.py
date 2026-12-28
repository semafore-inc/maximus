"""What may have run in a request that failed, for as long as the person goes on with that request.

"Send" was pressed, nobody knows whether it did anything, and the request fails. The app now offers Continue
and Try again. Both begin a new request, and the model may well write "Send" once more. So such a step stays
held, exactly as it was before the failure: the person is asked, and only their yes lets it out.

It ends with the next request that is about something else, with Stop, and when all is forgotten.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from . import messages as m
from .guiding import Mode
from .rules import plain
from .tasks import Step, describe
from .watching import Watcher

#: How the app begins what it sends for Continue, Show me where and Try again. See the table in the contract.
_CHOICES = tuple(
    plain(begin)
    for begin in (
        "Go on from where you stopped, and leave out what is done:",
        "Show me where to do this. Only point, do not click or type:",
        "Do only what is left of this request:",
    )
)
#: The person's own words for it, if they say nothing else.
_ONWARD = frozenset(
    {"go on", "go ahead", "continue", "carry on", "keep going", "resume", "finish it", "finish that"}
)
_POLITE = frozenset({"please", "ok", "okay", "now", "maximus", "just", "then", "and"})
#: Fewer words than that are in many requests. They only count if nothing else is said.
_TELLING = 3
#: How many wordings of one request are kept.
_KEEP = 10
#: After these results, a step has done nothing.
_NOTHING_DONE = frozenset({"cancelled", "stale", "denied", "refused"})


@dataclass(frozen=True)
class Unsettled:
    """The steps of a request that failed of which nobody knows what they did, by their ids."""

    words: tuple[str, ...]  #: The request, and how it was asked for again.
    steps: Mapping[str, m.Action]

    def without(self, step_id: str) -> Unsettled:
        """The same, once this step is known to have done nothing."""
        rest = {name: action for name, action in self.steps.items() if name != step_id}
        return replace(self, steps=MappingProxyType(rest))


def is_choice(text: str) -> bool:
    """Whether the app sent this for one of its buttons, such as Continue."""
    return plain(text).startswith(_CHOICES)


def goes_on(text: str, before: Iterable[str]) -> bool:
    """Whether these words go on with a request, or ask for the same thing again.

    In doubt they do not. A person who words it in another way asks for it anew.
    """
    said = plain(text)
    own = " ".join(word for word in said.split() if word not in _POLITE)
    return said.startswith(_CHOICES) or own in _ONWARD or any(_is_in(plain(one), said) for one in before)


def _is_in(request: str, said: str) -> bool:
    long = len(request.split()) >= _TELLING
    return bool(request) and (request == said or (long and f" {request} " in f" {said} "))


class Carrying(Watcher):
    """The part of a session that holds a step beyond the end of its request."""

    _unsettled: Unsettled | None = None
    _taken_up = ""  #: The request that goes on with it.

    def result(self, result: m.Result) -> None:
        """A result can come after the request has failed. Then it still says whether the step ran."""
        super().result(result)
        left = self._unsettled
        if left is None or result.id not in left.steps or result.epoch < self.epoch:
            return
        harmless = result.status in ("done", "failed") and result.serious is False
        if result.status in _NOTHING_DONE or harmless:
            self._unsettled = left.without(result.id)
            doubtful = self._gate.doubtful
            self._gate.doubtful = {name: action for name, action in doubtful.items() if name != result.id}

    def _take_up(self) -> None:
        """The person has finished saying something. If they go on with what failed, its steps are held again.

        Once for each request, because a yes may have let one out since.
        """
        left, task = self._unsettled, self.task
        if left is None or not left.steps or task is None or task.id == self._taken_up:
            return
        if not goes_on(self._request(), left.words):
            return
        self._taken_up = task.id
        for name, action in left.steps.items():
            self._gate.doubt(name, action)
        self.counters["held_unsettled"] += len(left.steps)
        names = ", ".join(describe(action) for action in left.steps.values())
        self._briefing.note(
            f"in the try before this one, this may have run already: {names}. Do not repeat it. "
            "If the picture does not show that it worked, ask the person"
        )

    def _left_behind(self, how: str) -> Unsettled | None:
        """What to keep when the request ends. To be asked before anything of it is forgotten."""
        task, before = self.task, self._unsettled
        if task is None:
            return before
        goes_on_with = before if task.id == self._taken_up else None
        if how == "done":  # if it was only shown, the person may still want it done
            return goes_on_with if self._mode in (Mode.SHOW, Mode.HELP) else None
        steps = {**self._gate.doubtful, **{s.id: s.action for s in self._mine() if self._may_have_run(s)}}
        if how in ("ignored", "left_out") and not steps:
            return before  # those words were not for us, so they began nothing
        words = (*(goes_on_with.words if goes_on_with is not None else ()), self._request())
        return Unsettled(words[-_KEEP:], MappingProxyType(steps)) if steps else None

    def _may_have_run(self, step: Step) -> bool:
        """Whether one more of this step could do it twice. What the gate holds already is not asked about."""
        if step.action.draws or step.action.kind == "scroll":
            return False
        ran = step.status == "done" or (step.status == "failed" and step.serious is True)
        return step.waiting or (ran and step.verdict != "yes" and self._may_be_out(step))

    def _end_task(self, how: str) -> None:
        left = self._left_behind(how)
        super()._end_task(how)
        self._unsettled = left
