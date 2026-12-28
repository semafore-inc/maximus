"""When a question is not worth asking yet, because its answer would most likely be thrown away.

A step that still runs brings its result within a moment, and what the model writes without it is broken off
or waits. The first picture after a click is often from the middle of what the click opened: a step written
from it is held for another look, or is the same step once more. And while only a clock has moved since a
click, the model sees the screen as it was and writes the click again. Each costs a whole question. So the
model is asked once the result is there, once the click shows, and once the screen has stood still for a
moment, but never much later.

New words never wait for the screen. A step after which no picture came, or only one like the one before it,
is asked about as before, and so is every step on a device that does not say what part of a picture is new.
"""

from __future__ import annotations

import math

from .changes import has_changed
from .growing import Growing
from .tasks import Step

#: Seconds without a picture that shows much of a change. The device sends four a second while it changes.
STILL = 0.3
#: So long after a step ended, the model is asked whatever the screen does. A film never stands still.
AT_MOST = 0.8
#: So long a click may take to show, if pictures come that show only something else. After that the model is
#: asked what it makes of it. Asked at once, it writes the click again, and the server waits longer than this.
SHOWS_BY = 2.0
#: Steps at a place. What they do shows there, or in much of the screen. A key may change nothing to see.
PLACED = frozenset({"click", "double_click", "right_click", "drag"})
#: Steps that open or move something. A text is there when its step ends, and a scroll is seen at once.
OPENS = PLACED | {"open_app", "key"}


class Steady(Growing):
    """Puts a question off for a moment, in these cases only."""

    _moved_at = -math.inf  #: When the last picture came that showed much of a change.

    def _note_effects(self) -> None:
        super()._note_effects()
        last = self._last_ended()
        if last is not None and self._moved_much(last):
            self._moved_at = self._now()

    def _delay(self) -> float | None:
        delay = super()._delay()
        if delay is None or self.task is None or self._look_after is not None or self._sees_nothing_new():
            return delay
        now = self._now()
        result, calm = self._until_result(now), self._until_calm(now)
        self._note_waits(result=result, calm=calm)
        return max(delay, result, calm)

    def _until_result(self, now: float) -> float:
        """Seconds until the steps that are out have answered, or have had the time that one gets."""
        out = [s for s in self._mine() if self._runs(s) and not s.action.draws]
        return max((s.sent + self.options.after_step - now for s in out), default=0.0)

    def _until_calm(self, now: float) -> float:
        """Seconds until the last step shows and the screen stands still. New words never wait for that."""
        task, last = self.task, self._last_ended()
        if task is None or last is None or self._briefing.has_words(self._transcript, task.utterances):
            return 0.0
        if last.status != "done" or last.verdict == "yes" or not self._shows(last):
            return 0.0
        if last.action.kind in PLACED and self._only_else_moved(last):
            return last.ended + SHOWS_BY - now
        if last.action.kind not in OPENS or self._moved_at < last.ended:
            return 0.0
        return min(self._moved_at + STILL, last.ended + AT_MOST) - now

    def _only_else_moved(self, last: Step) -> bool:
        """Whether the screen has changed since this step was written, but only as a clock far from it does.

        A screen that is the same as before says nothing, and nobody waits for that. Nor if nobody knows what
        the step was written for, or what part of a picture is new.
        """
        before, latest = self.frames.get(last.frame), self.frames.latest
        if before is None or latest is None or before.data == latest.data:
            return False
        return not has_changed(before, latest, last.action)

    def _moved_much(self, last: Step) -> bool:
        """Whether the newest picture differs from the one before it by more than a caret or a clock.

        Without the parts that are new, nobody can tell those from a window, so nothing waits for them.
        """
        oldest = self.frames.oldest
        pictures = () if oldest is None else self.frames.after(oldest)
        if len(pictures) < 2 or pictures[-1].areas is None:
            return False
        return has_changed(pictures[-2], pictures[-1], last.action)
