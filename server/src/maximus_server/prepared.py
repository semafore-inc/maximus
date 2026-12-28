"""Keeps the steps that wait for the end of a sentence ready to go.

When the sentence ends, there should be nothing left to find out. So while a step waits, each new picture is
looked at for it. If the page has moved with its control, a step that one click undoes goes there. If the
control is gone, or if a text or a key is for another screen, the model is asked at once, while the person is
still speaking, and not only when the step should go out. That happens once until another step goes out, so
neither a film nor a control that comes and goes has it asked again and again. All of this only compares lists
that are here already.
"""

from __future__ import annotations

from dataclasses import replace
from enum import Enum

from .controls import Control
from .harmless import only_moves_around
from .messages import Action
from .moved import moved_together, stands_at
from .overtaken import Overtaken
from .rules import plain
from .seeing import Frame
from .tasks import is_named
from .trying import CLICKS

Controls = tuple[Control, ...] | None


class Now(Enum):
    """What became of the control of a step."""

    SAME = "same"
    MOVED = "moved"
    GONE = "gone"
    UNKNOWN = "unknown"


def where_now(action: Action, before: Controls, now: Controls) -> tuple[Now, Action]:
    """Finds the control of a click in a newer list, and the step as it has to be there.

    ``before`` is the list of the picture that the step was written from. An empty list proves nothing. A
    control of the same name elsewhere may be the one of another dialog, so it counts as the same one only if
    the page moved as a whole.
    """
    if action.kind not in CLICKS or action.target is None or not before or not now:
        return Now.UNKNOWN, action
    name = plain(action.target.label)
    was = [one for one in before if name and plain(one.label) == name]
    meant = next((one for one in was if stands_at(one, action)), None)
    if meant is None:
        return Now.UNKNOWN, action
    there = [one for one in now if plain(one.label) == name and one.role == meant.role]
    if not there:
        return Now.GONE, action
    if any(stands_at(one, action) for one in there):
        return Now.SAME, action
    if len(was) > 1 or len(there) > 1 or not moved_together(there[0], meant, before, now):
        return Now.GONE, action
    return Now.MOVED, replace(action, x=there[0].x, y=there[0].y)


class Prepared(Overtaken):
    """Looks at the steps that wait whenever something new shows."""

    _looked_early: int | None = None  #: How many steps had gone out when the model last had to look early.

    def _note_effects(self) -> None:
        super()._note_effects()
        self._look_at_waiting()

    def _release(self) -> None:
        self._look_at_waiting()
        super()._release()

    def _look_at_waiting(self) -> None:
        """Not while the model answers: it may be naming these steps again, just as they are."""
        if self.task is None or self._turn is not None or not self._gate.queue:
            return
        first, frame = self._gate.queue[0]
        if first.kind in ("type", "key") or not is_named(first):
            if self._is_for_another_screen(first, frame) and not self._looked and self._may_look_early():
                self._look_first(first, frame)  # which drops it, and has the model look
                self._looked = False  # the screen may be another one again when the step should go out
            return
        found = [(old, *self._found_again(old, seen)) for old, seen in self._gate.queue]
        if any(how is Now.GONE for _, how, _, _ in found):
            if not self._may_look_early():
                return  # the device compares the name of what is there when the step comes
            self.counters["waited_for_gone"] += 1
            self._drop_queue("its control does not show any more")
            self._go_on = True
            return
        moved = {id(old): new for old, how, new, _ in found if how is Now.MOVED}
        if moved:
            self.counters["waiting_moved"] += len(moved)
            self._gate.queue = [(new, seen) for _, _, new, seen in found]
            self._waits = tuple(replace(w, action=moved.get(id(w.action), w.action)) for w in self._waits)

    def _may_look_early(self) -> bool:
        """Whether the model did not have to look early since the last step. From now on, it did."""
        sent = self.counters["actions"]
        first, self._looked_early = self._looked_early != sent, sent
        return first

    def _found_again(self, action: Action, frame: Frame) -> tuple[Now, Action, Frame]:
        """Where the control of this step is in the newest picture whose controls are known.

        A step that one click does not undo never goes to another place by itself. It counts as gone.
        """
        newer = [p for p in self.frames.after(frame.number) if p.number > frame.number]
        named = next((p for p in reversed(newer) if self.frames.names(p.number)), None)
        if named is None or named.display != frame.display:
            return Now.UNKNOWN, action, frame
        how, step = where_now(action, self.frames.names(frame.number), self.frames.names(named.number))
        if how is not Now.MOVED:
            return how, action, frame
        harmless = only_moves_around(action) or self._one_click_undoes(action)
        return (how, step, named) if harmless else (Now.GONE, action, frame)
