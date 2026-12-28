"""Settles from facts whether a step worked, before anybody asks the checking model. See ``judge.py``.

A step that worked is settled as soon as the device's facts say so, and that costs no time and no question.
That it did nothing is only said in place of a question that is due. Every other step goes to the model.

Which facts count for a step is decided here: the last list of controls that no later step can have changed,
and only if no earlier one may still have been showing.
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from .changes import MOVES, NEAR, has_changed
from .checker import Verdict
from .controls import Control
from .device_facts import Reading
from .effects import Expects, expected
from .judge import Facts, Local, is_consequential, judge
from .messages import Target
from .seeing import Area, Frame
from .state import State
from .tasks import Step
from .two_lists import MENU_BAR_HIGH, Listed, came, kind, rows

log = logging.getLogger("maximus.checks")

#: The device lists the controls once the screen has stood still for a moment. So long after a step, the
#: model is not asked yet if such a list may settle it.
LISTED_BY = 0.8
#: The device says so only of a step that did nothing.
_DID_NOTHING = frozenset({"cancelled", "stale", "refused", "denied"})
#: Steps of these kinds bring no control and take none away, however late they show.
_BRING_NOTHING = frozenset({Expects.TEXT, Expects.FOCUS, Expects.HIDDEN, Expects.NOTHING})
#: What a list of controls may settle.
_IN_LISTS = frozenset({Expects.OPENS, Expects.COUNT, Expects.CHANGE, Expects.VIEW})


@dataclass(frozen=True)
class Tally:
    """How the steps of one request were checked. Numbers only."""

    worked: int = 0
    nothing: int = 0
    by_model: tuple[str, ...] = ()  #: Its answers about steps: yes, no or unsure.
    questions: int = 0

    def told(self, how: str) -> str:
        """One line for the log, without a word of the person or the screen."""
        yes, no, unsure = (self.by_model.count(answer) for answer in ("yes", "no", "unsure"))
        return (
            f"a request ({how}) had its steps checked: {self.worked + self.nothing} settled from facts "
            f"({self.worked} worked, {self.nothing} did nothing), {yes + no + unsure} by the model "
            f"({yes} yes, {no} no, {unsure} unsure), {self.questions} questions to it"
        )


class Settler(State):
    """The part of a session that knows what became of a step without asking."""

    _readings: Mapping[str, Reading] = MappingProxyType({})  #: What the device read around each step.
    _arrived: Mapping[int, int] = MappingProxyType({})  #: Which arrival each kept picture was.
    #: The number of the picture that proved each step.
    _proved_in: Mapping[str, int] = MappingProxyType({})
    #: When a picture came first that shows more since a step than a clock.
    _first_shown: Mapping[str, float] = MappingProxyType({})
    _tally: Tally = Tally()
    _checks_goal = False  #: Whether the check that is under way is also about the whole request.

    # ---- hooks ---------------------------------------------------------------------------------

    def _judge_step(self, step: Step, verdict: Verdict, saw: int, *, by_facts: bool = False) -> None:
        """What follows from a verdict. :class:`~maximus_server.proof.Prover` does it."""
        raise NotImplementedError

    def _put_check_off(self) -> None:
        """Ends a check that is under way. :class:`~maximus_server.proof.Prover` does it."""
        raise NotImplementedError

    def _may_be_out(self, step: Step) -> bool:
        """Whether a step may have sent something. :class:`~maximus_server.proof.Prover` knows."""
        raise NotImplementedError

    def _shows_its_own(self, step: Step) -> bool:
        """Whether a picture shows a change of its own. :class:`~maximus_server.holding.Holder` knows."""
        raise NotImplementedError

    # ---- settling ------------------------------------------------------------------------------

    def _settle_from_facts(self, due: Collection[str] = ()) -> bool:
        """Judges every step that nobody has judged. ``due`` are those that the model would be asked about.

        Whether any was settled.
        """
        self._note_arrival()
        if self.task is None or self._rests or self._sees_nothing_new():
            return False
        settled = False
        for step in self._mine():
            settled = self._settle_one(step, step.id in due) or settled
        looked, _ = self._looked_at
        if settled and self._looking is not None and not self._checks_goal:
            open_still = [s for s in self._mine() if s.id in looked and s.verdict is None]
            if not open_still:
                self._put_check_off()  # nobody waits for its answer any more
        return settled

    def _settle_one(self, step: Step, is_due: bool) -> bool:
        if step.status != "done" or step.action.draws or step.verdict not in (None, "unsure"):
            return False
        said, proof, by_list = self._judge_from_facts(step)
        if said is Local.CANNOT_TELL or (said is Local.NOTHING and not is_due):
            return False
        if said is Local.CONFIRMED and not self._is_in_picture(step, proof, by_list):
            return False  # the model would take it for one that did nothing, and it would go out again
        seen = self._arrived.get(proof, self.frames.seen)
        self._judge_step(step, Verdict(said.value), seen, by_facts=True)
        now = self.steps.get(step.id)
        if now is None or now.verdict != said.value:
            return False
        worked = said is Local.CONFIRMED
        self._tally = replace(
            self._tally, worked=self._tally.worked + worked, nothing=self._tally.nothing + (not worked)
        )
        self.counters["settled_worked" if worked else "settled_nothing"] += 1
        self._note_proof(step, proof)
        return True

    def _judge_from_facts(self, step: Step) -> tuple[Local, int, bool]:
        """What the facts say, the number of the picture to go with them, and whether its list says so."""
        before, latest = self._list_of(step.frame), self.frames.latest
        newest = latest.number if latest is not None else 0
        if self._may_be_out(step) or is_consequential(step, before):
            return Local.CANNOT_TELL, newest, False
        read = Facts(before, reading=self._readings.get(step.id), next_focus=self._next_focus(step))
        if (said := judge(step, read)) is not Local.CANNOT_TELL:
            return said, newest, False
        number = self._listed_after(step)
        if number is None:
            return Local.CANNOT_TELL, newest, False
        calm = before is not None and self._was_calm(step, before)
        still = self._now() >= step.ended + self.options.proof - 0.002 and not self._shows_its_own(step)
        after = self._list_of(number)
        return judge(step, replace(read, after=after, alone=True, calm=calm, still=still)), number, True

    def _is_in_picture(self, step: Step, number: int, by_list: bool) -> bool:
        """Whether a picture shows a change that can only be the one of this step.

        That a step worked is known before anybody can see it: the device reads a control right away, and a
        list is newer than its picture. A step counts as done for the model only from a picture that shows
        it. Of two steps that ran without a picture in between, nobody can say which one that is.
        """
        shown, mine = self.frames.get(number), [s for s in self._mine() if not s.action.draws]
        if shown is None or shown.areas is None or not step.after or number <= step.after:
            return False
        began = min(s.frame for s in mine)
        if began < shown.since or not self._ran_apart(step, number):
            return False
        if step.action.kind == "open_app":  # it has no place, and another app changes much
            at_end = self.frames.get(step.after)
            return at_end is not None and has_changed(at_end, shown, step.action)
        often = Counter(_place(area) for area in shown.areas if area.number <= began)
        new = [a for a in shown.areas if a.number > step.after and often[_place(a)] < MOVES]
        return any(_touches(area, x, y) for area in new for x, y in self._places_of(step, number, by_list))

    def _places_of(self, step: Step, number: int, by_list: bool) -> set[tuple[int, int]]:
        """Where the change of a step shows. A clock, a film or a banner changes something elsewhere.

        If a list says that something came or went, that has to show: a button also changes when it is
        pressed. Else it is where the step went. A text and a key go to the control that had the keyboard,
        and the list says where that is, if no other one has its name.
        """
        before, after, hit = self._list_of(step.frame) or (), self._list_of(number) or (), step.found
        moved = (*came(before, after), *came(after, before)) if by_list else ()
        if moved:
            return {(one.x, one.y) for one in moved}
        if step.action.x is not None and step.action.y is not None:
            return {(step.action.x, step.action.y)}
        named = kind(Control(hit.label, hit.role, 0, 0)) if hit is not None else None
        there = {(one.x, one.y) for one in before if kind(one) == named}
        return there if len(there) == 1 else set()

    def _ran_apart(self, step: Step, number: int) -> bool:
        """Whether every other step was over before this one, or ran only after this picture."""
        others = self._ran_besides(step)
        return all(s.frame >= number if s.sent > step.sent else self._had_shown(s, step) for s in others)

    def _had_shown(self, earlier: Step, step: Step) -> bool:
        """Whether an earlier step had its time, or was seen, before this one was written."""
        had_time = earlier.status == "done" and earlier.ended + self.options.proof <= step.sent
        return had_time or self._proved_in.get(earlier.id, math.inf) <= step.frame

    def _until_listed(self, steps: list[Step]) -> float:
        """Seconds until a list of controls should be there that may settle the first of these steps."""
        waits = [
            self._first_shown.get(step.id, step.ended) + LISTED_BY - self._now()
            for step in steps
            if self._may_be_listed(step)
        ]
        return min(waits, default=0.0)

    def _until_it_moves(self, steps: list[Step]) -> float:
        """Seconds until a picture may show more than a clock that moved before these steps as well.

        Until then, the model could only say that it cannot tell. The first step that had its time ends this,
        or steps that go out one after the other would put the check off for ever.
        """
        latest = self.frames.latest
        if latest is None or not steps:
            return 0.0
        ends = [(step, self.frames.get(step.after or 0)) for step in steps]
        if not all(end is not None and self._only_moves_by_itself(end, latest) for _, end in ends):
            return 0.0
        return min(step.ended + self.options.proof - self._now() for step, _ in ends)

    def _may_be_listed(self, step: Step) -> bool:
        """Whether a list may settle this step, and has not come. A device that sent none sends none now."""
        before = self._list_of(step.frame)
        if before is None or step.status != "done" or self._listed_after(step) is not None:
            return False
        if self._may_be_out(step) or is_consequential(step, before) or not self._is_alone(step):
            return False
        return expected(step.action, before, serious=False) in _IN_LISTS

    # ---- which facts belong to a step ------------------------------------------------------------

    def _ran_besides(self, step: Step) -> list[Step]:
        """The other steps of this request that ran, or may have run."""
        mine = (s for s in self._mine() if s.id != step.id and not s.action.draws)
        return [s for s in mine if s.status not in _DID_NOTHING]

    def _is_alone(self, step: Step) -> bool:
        """Whether what is new since a step cannot come from one that was sent before it."""
        return all(self._is_over(s, step) for s in self._ran_besides(step) if s.sent <= step.sent)

    def _is_over(self, earlier: Step, step: Step) -> bool:
        """Whether all that an earlier step did was there in the picture that this one was written from."""
        if self._brings_nothing(earlier):
            return True
        return earlier.status == "done" and self._had_shown(earlier, step)

    def _brings_nothing(self, step: Step) -> bool:
        listed = self._list_of(step.frame)
        return expected(step.action, listed, serious=step.serious) in _BRING_NOTHING

    def _listed_after(self, step: Step) -> int | None:
        """The newest picture with a list that shows this step, and nothing of any other one."""
        before = self.frames.get(step.frame)
        if not step.after or before is None or not self._is_alone(step):
            return None
        besides = [s for s in self._ran_besides(step) if not self._brings_nothing(s)]
        later = (s.frame for s in besides if s.sent > step.sent)
        until = min(later, default=math.inf)
        numbers = [
            f.number
            for f in self._kept()
            if step.after < f.number <= until
            and f.display == before.display
            and self._list_of(f.number) is not None
        ]
        return max(numbers, default=None)

    def _kept(self) -> tuple[Frame, ...]:
        oldest = self.frames.oldest
        return () if oldest is None else self.frames.after(oldest)

    def _list_of(self, number: int) -> Listed | None:
        return self.frames.names(number)

    def _was_calm(self, step: Step, before: Listed) -> bool:
        """Whether nothing moved from the picture of a step until it ran, and no row came by itself before."""
        frame, at_end = self.frames.get(step.frame), self.frames.get(step.after or 0)
        if frame is None or at_end is None:
            return False
        if frame.data != at_end.data and not self._only_moves_by_itself(frame, at_end):
            return False
        ran = [s for s in self._ran_besides(step) if s.sent < step.sent]
        since = max((self._proved_in.get(s.id, 0) or s.after or s.frame for s in ran), default=0)
        kept = [f.number for f in self._kept() if min(since, step.frame) <= f.number <= at_end.number]
        there = sorted(map(kind, rows(before)))
        earlier = [listed for number in kept if (listed := self._list_of(number)) is not None]
        return bool(earlier) and all(sorted(map(kind, rows(one))) == there for one in earlier)

    def _only_moves_by_itself(self, before: Frame, now: Frame) -> bool:
        """Whether only places changed that are in the menu bar, or that kept changing before the first step.

        One change is no proof: the person may have written where a step writes now.
        """
        began = min((s.frame for s in self._mine() if not s.action.draws), default=0)
        if now.areas is None or now.since > began:
            return False
        often = Counter(_place(area) for area in now.areas if area.number <= began)
        new = [area for area in now.areas if area.number > before.number]
        return all(often[_place(area)] >= MOVES or area.y + area.height <= MENU_BAR_HIGH for area in new)

    def _next_focus(self, step: Step) -> Target | None:
        """What had the keyboard when the very next step ran, if that was a text or a key."""
        later = [s for s in self._mine() if s.sent >= step.sent and s.id != step.id and not s.action.draws]
        ran = sorted((s for s in later if s.ended and s.ended >= step.ended), key=lambda s: s.ended)
        first = ran[0] if ran else None
        if first is None or first.status != "done" or first.action.kind not in ("type", "key"):
            return None
        return first.found

    # ---- what is remembered ----------------------------------------------------------------------

    def _note_reading(self, step: Step, reading: Reading | None) -> None:
        if reading is not None:
            self._readings = {**self._readings, step.id: reading}

    def _note_arrival(self) -> None:
        latest = self.frames.latest
        if latest is not None and self._arrived.get(latest.number) != self.frames.seen:
            kept = {f.number for f in self._kept()}
            known = {number: at for number, at in self._arrived.items() if number in kept}
            self._arrived = {**known, latest.number: self.frames.seen}
            self._note_shown(latest)

    def _note_shown(self, latest: Frame) -> None:
        new = [s for s in self._mine() if s.id not in self._first_shown and s.after and s.ended]
        ends = {s.id: self.frames.get(s.after) for s in new if s.after and latest.number > s.after}
        shown = [n for n, end in ends.items() if end and not self._only_moves_by_itself(end, latest)]
        self._first_shown = {**self._first_shown, **dict.fromkeys(shown, self._now())}

    def _note_proof(self, step: Step, picture: int) -> None:
        self._proved_in = {**self._proved_in, step.id: picture}

    def _count_verdict(self, answer: str) -> None:
        self._tally = replace(self._tally, by_model=(*self._tally.by_model, answer))

    def _tell_checks(self, how: str) -> None:
        """One line for a request that is over, unless nothing was checked."""
        tally, self._tally = self._tally, Tally()
        self._readings, self._proved_in, self._first_shown = {}, {}, {}
        if tally != Tally():
            log.info(tally.told(how))


def _place(area: Area) -> tuple[int, int, int, int]:
    return area.x, area.y, area.width, area.height


def _touches(area: Area, x: int, y: int) -> bool:
    across = area.x - NEAR <= x <= area.x + area.width + NEAR
    return across and area.y - NEAR <= y <= area.y + area.height + NEAR
