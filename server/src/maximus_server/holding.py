"""Steps that do not go to the device now: they wait, they are left out, or the person is asked first."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from itertools import pairwise

from . import messages as m
from .changes import has_changed, moved_by_itself
from .gate import NO_PICTURE
from .lines import BadLine, parse_line
from .moved import has_moved
from .proof import Prover
from .rules import may_limit, needs_finished_speech, plain
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .tasks import (
    Step,
    describe,
    hits_the_same,
    is_named,
    may_not_show,
    moves_on,
    near,
    only_selects,
    opens,
    same_place,
    told,
)
from .tasks import is_again as same_label
from .trying import CLICKS, MAY_BE_OUT, aims_anew, what_ran

#: How often the same step goes out if nobody can tell what it does, unless the person says more.
MOST = 2
#: So many changes just before a step, none of them ours, mean that something moves on the screen.
MOVES = 2


class Holder(Prover):
    """The part of a session that keeps steps back."""

    _began: tuple[str, float] = ("", -1.0)  # the newest sentence, and when its first word came
    _waits_for_last: bool = False  #: The model wrote steps again that were under way, so it has to see them.
    _agreed: tuple[m.Action, ...] = ()  #: Steps that the person was asked about, in this request.
    _looked: bool = False  #: Whether a step was held for a newer picture since the last one went out.

    # ---- what is still being said ------------------------------------------------------------

    def _must_hear_all(self, action: m.Action) -> bool:
        """Whether a step must not start from half a sentence."""
        return needs_finished_speech(action) or (
            action.kind == "type" and self._is_being_said(action.text or "")
        )

    def _is_being_said(self, text: str) -> bool:
        """Whether an unfinished sentence ends with this text, so that more of it may follow."""
        words = plain(text).split()
        said = (plain(self._transcript.text(name)).split() for name in self._open)
        return bool(words) and any(one[-len(words) :] == words for one in said)

    # ---- a screen that may have changed ---------------------------------------------------------

    def _look_first(self, action: m.Action, frame: Frame, before: m.Action | None = None) -> bool:
        """Whether the model has to see a newer picture before this step goes out.

        The device compares the label of a control with the real one, so a click needs no other look. Text and
        keys go to whatever has the focus. They are held once if the screen has changed, and then go out even
        if a video plays on. ``before`` is the step before it in the same answer.
        """
        if action.draws or action.kind in ("scroll", "open_app"):
            return False
        if self._turn is not None and self._turn.lost and not is_named(action):
            why = "a step before it was not in the format"
        elif before is not None and opens(before) and not self._goes_with(action, before):
            why = "the step before it may have opened something"
        elif not is_named(action) and self._may_be_astray(frame):
            why = "nobody knows whether the text before it is in the right field"
            self._blind = max(1, self._blind)  # so the next question waits for a picture of that text
        elif not self._looked and self._is_for_another_screen(action, frame):
            self._looked, why = True, "the screen has changed since you were asked"
        else:
            return False
        self.counters["looked_first"] += 1
        self._drop_queue("the screen has changed")
        self._briefing.note(
            f"not sent: {describe(action)}, because {why}. Look at the newest picture. "
            "Write the step again if it is still right there."
        )
        self._finishing = self._was_done = None
        if self._turn is not None:
            self._turn.ended = "look"
        self._go_on = True
        return True

    def _may_be_astray(self, frame: Frame) -> bool:
        """Whether a text may be in a wrong field, and the model has not seen yet where it is.

        Return would send what is in that field. If no picture comes, this ends after a while.
        """
        texts = [s for s in self._mine() if s.astray and s.verdict != "yes" and self._has_time(s)]
        return any(frame.number <= (s.after or s.frame) for s in texts)

    @staticmethod
    def _goes_with(action: m.Action, before: m.Action) -> bool:
        """Whether a step may follow one that opens something, without a look in between.

        The device compares a name first, and the same key twice is on purpose.
        """
        return is_named(action) or only_selects(action) or (action.keys or "") == before.keys

    def _wait_for_effect(
        self, action: m.Action, until: float, turn: Turn, ran: m.Action | None = None
    ) -> None:
        """A program may need a moment, and something else may move meanwhile: a new picture proves little."""
        self._briefing.note(f"{what_ran(action, ran)}. The program may need a moment to show it.")
        turn.ended = "look"
        self._go_on, self._rest_until = True, until

    def _until_last_shows(self, now: float) -> float:
        """Seconds until a picture shows the last step, or until it had its time and changed nothing.

        Without that picture, the model cannot know what came of a step that was not sent again.
        """
        mine = [s for s in self._mine() if not s.action.draws]
        if not self._waits_for_last or not mine:
            return 0.0
        if any(map(self._runs, mine)):
            return self.options.after_step  # its result comes sooner, or it is given up
        last = max(mine, key=lambda s: s.ended)
        latest, at_its_end = self.frames.latest, self.frames.get(last.after or 0)
        same = latest is None or (at_its_end is not None and at_its_end.data == latest.data)
        if last.status == "done" and (same or not self._shows(last)):
            return last.ended + self.options.proof - now
        return self._until_told_apart([last]) - now

    def _missed_before(self, action: m.Action, turn: Turn) -> list[Step]:
        """Clicks on the same thing at another place that have changed nothing on the screen."""
        known = [s for s in self._mine() if s.id in turn.unseen and not self._shows_effect(s)]
        return [s for s in known if same_label(action, s.action) and aims_anew(action, s)]

    def _may_repeat(self, action: m.Action, steps: list[Step], turn: Turn) -> list[Step]:
        """The steps that this one may repeat. After another step with an effect, it is a new one.

        "Open", "Back" and "Open" again are three steps. So are two with an app opened in between, and a key,
        or a text for no named field, after a click: that moved the keyboard. So is a key after a text of a
        later answer. In the same answer, the model may only not have seen yet that both ran.
        """
        moves = ("open_app", *(CLICKS if action.target is None and action.x is None else ()))
        moved = [
            n for n, s in enumerate(steps) if s.action.kind in moves and not same_label(action, s.action)
        ]
        since = steps[moved[-1] + 1 :] if moved else steps  # those of one answer went out at the same time
        texts = [s for s in steps if s.action.kind == "type" and action.keys is not None]
        since = [s for s in since if not self._is_overlaid(s)]
        # The effect of another step says nothing about one that has not had its time and does not show.
        since = [s for s in steps if s in since or self._is_open(s, turn)]
        return [s for s in since if not any(t.sent > s.sent and t.frame != s.frame for t in texts)]

    def _is_open(self, step: Step, turn: Turn) -> bool:
        """Whether nobody could know yet, when the model was asked, what this step did.

        A step of a later answer shows that the model has gone on, unless it wrote this one again meanwhile.
        """
        later = [s for s in self._mine() if s.sent > step.sent and s.frame != step.frame]
        others = any(not same_label(s.action, step.action) for s in later)
        if others and step.id not in self._wanted_again | self._too_soon:
            return False
        if self._runs(step):
            return step.sent < turn.at
        early = step.status == "done" and step.sent < turn.at < self._had_time(step)
        return early and not self._shows_clearly(step, turn.frame)

    def _is_overlaid(self, step: Step) -> bool:
        """Whether a step of a later answer had an effect, and may have undone this one.

        Within one answer nobody knows which step a change comes from.
        """
        later = [s for s in self._mine() if s.sent > step.sent and s.frame != step.frame]
        others = [s for s in later if not s.action.draws and not same_label(s.action, step.action)]
        return any(s.status == "done" and self._shows_clearly(s) for s in others)

    def _until_last_apart(self) -> float:
        last = max((s for s in self._mine() if s.status == "done"), key=lambda s: s.ended, default=None)
        if last is None or last.action.draws or self._shows_each(last):
            return 0.0
        return self._until_told_apart([last])

    def _shows_each(self, last: Step) -> bool:
        """Whether as many pictures brought a change as steps ran in this answer, so that none is missing.

        A clock is no change. A window that opens in several pictures counts too often, so this may only end a
        wait of a moment, and allows no step.
        """
        steps = [
            s for s in self._mine() if s.frame == last.frame and s.status == "done" and not s.action.draws
        ]
        first = min(steps, key=lambda s: s.ended)
        pictures = self.frames.after(first.after or 0)
        changes = [
            now for was, now in pairwise(pictures) if any(has_changed(was, now, s.action) for s in steps)
        ]
        return len(changes) >= len(steps) and changes[-1].number > (last.after or 0)

    def _until_told_apart(self, same: list[Step]) -> float:
        """When a picture shows this step, and not only another one of the same answer that ran before it."""
        mine = [s for s in self._mine() if not s.action.draws]
        mixed = [s for s in same if any(o.frame == s.frame and o.id != s.id for o in mine)]
        return max((s.ended + self.options.after_step for s in mixed), default=0.0)

    def _shows_clearly(self, step: Step, saw: Frame | None = None) -> bool:
        """Whether a picture or the check proves an effect, and not only a clock or a video that moved.

        A click shows close by, or changes much. A key has no place, so only the check can prove it. If the
        model ``saw`` an older picture than the newest, that one counts:
        it writes a step again because the effect is not in its own picture.
        """
        before, now = self.frames.get(step.frame), saw or self.frames.latest
        if step.verdict in ("yes", "no"):
            return step.verdict == "yes" and (saw is None or step.proved <= self._asked_with)
        if before is None or now is None or now.areas is None or step.action.x is None:
            return False
        if self._may_be_of_another(step):
            return False
        return now.number > (step.after or 0) and has_changed(before, now, step.action)

    def _may_be_of_another(self, step: Step) -> bool:
        """Whether another step ran without a picture between the two, so a change may be from that one."""
        ran = [s for s in self._mine() if s.id != step.id and s.status == "done" and not s.action.draws]
        until = step.after or step.frame
        return any(s.frame <= until and step.frame <= (s.after or s.frame) for s in ran)

    def _moves_by_itself(self, now: Frame) -> bool:
        """Whether nothing changed since the work began but what would have moved anyway."""
        mine = [s for s in self._mine() if not s.action.draws]
        first = self.frames.get(min((s.frame for s in mine), default=0))
        return first is not None and moved_by_itself(first, now, len(mine))

    def _moved(self, action: m.Action, turn: Turn, steps: list[Step]) -> frozenset[str]:
        """The clicks on this same button from before it moved, for instance because a banner came."""
        if action.kind not in CLICKS or turn.frame is None:
            return frozenset()
        now = self.frames.names(turn.frame.number)
        others = [s for s in steps if not near(action, s.action)]
        return frozenset(
            s.id for s in others if has_moved(action, s.action, self.frames.names(s.frame or 0), now)
        )

    def _needs_a_look(
        self, action: m.Action, same: list[Step], turn: Turn, moved: frozenset[str] = frozenset()
    ) -> bool:
        """Whether a step had no effect the last time, or no clear one several times. Then a look comes first.

        Several keys in one answer are on purpose, and so are many that only move through something. If the
        button has ``moved``, much of the screen changed, and that proves nothing.
        """
        since = self._began[1]
        # A sound or a new sentence takes nothing back, so a step that nobody could see yet still counts.
        ran = [s for s in same if s.sent < turn.at and (s.sent >= since or turn.at < self._had_time(s))]
        saw, latest = turn.frame, self.frames.latest
        if moves_on(action) or not ran or self.task is None or saw is None or latest is None:
            return False
        last = max(ran, key=lambda s: s.ended)
        clear = last.id not in moved and self._shows_clearly(last, saw)
        until = last.ended + self.options.proof
        waits = self._now() < self._had_time(last)
        # The model was asked before the step had its time. Its picture is no proof, however late it answers.
        early = turn.at < self._had_time(last)
        # A button also changes when it is pressed, so a change alone proves nothing before that time is up.
        if clear and (last.verdict == "yes" or not (early or self._may_be_out(last))):
            return False
        self._wanted_again |= {last.id}  # so somebody looks what it did
        came = early and (last.verdict == "yes" or self._shows_more(saw, latest, last, action))
        if waits or came:
            self._wait_for_effect(action, 0.0 if came else until, turn)
            self._awaited = None if came else (action, saw)
            return True
        if last.sent >= since and last.verdict != "yes" and self._may_be_out(last):
            self._wait_for_picture(action, last.action)
            return True
        return self._leads_to_nothing(action, [s for s in ran if s.sent >= since], turn)

    async def _have_it_checked(self, raw: str, turn: Turn) -> None:
        """Before a step goes out again: has the one before it checked, if only a change speaks for it.

        The answer waits for that. Else the model would be asked the same once more, with the same picture.
        """
        step = self._only_changed(raw, turn)
        if step is None:
            return
        self._wanted_again |= {step.id}
        self._maybe_check()
        checks, until = self.counters["checks"], self._now() + self.options.check_again
        while self._checking and self.counters["checks"] == checks and self._now() < until - 0.002:
            await asyncio.sleep(0.02)
            if self._turn is not turn:
                return

    def _only_changed(self, raw: str, turn: Turn) -> Step | None:
        """The step that this line repeats, if only a change close to it speaks for it."""
        try:
            action = parse_line(raw).action
        except BadLine:
            return None
        if action is None or action.kind not in CLICKS or turn.frame is None:
            return None
        mine = [s for s in self._mine() if not s.action.draws]
        again = [s for s in self._may_repeat(action, mine, turn) if same_place(action, s.action)]
        same = [s for s in again if s.status == "done"]
        last = max(same, key=lambda s: s.ended, default=None)
        if last is None or last.verdict is not None:
            return None
        if turn.at >= self._had_time(last) and not self._may_be_out(last):
            return None
        return last if self._shows_clearly(last, turn.frame) else None

    def _had_time(self, step: Step) -> float:
        """When a program has had the time to show this step."""
        return step.ended + self.options.proof - 0.002

    @staticmethod
    def _shows_more(saw: Frame, latest: Frame, last: Step, action: m.Action) -> bool:
        """Whether anything but a clock or a film is new since the picture that the model saw."""
        if has_changed(saw, latest, action):
            return True
        if latest.areas is None or latest.data == saw.data:
            return False
        # What the steps before it changed did not move by itself.
        return not moved_by_itself(saw, latest, 1, since=last.frame or 0)

    def _is_checked_at_once(self, action: m.Action) -> bool:
        """Whether this is one more of a step that only the check could tell worked. So nobody waits then."""
        return any(s.id in self._wanted_again and same_label(action, s.action) for s in self._mine())

    def _leads_to_nothing(self, action: m.Action, ran: list[Step], turn: Turn) -> bool:
        """Whether a step went out several times and nothing changed. Then the person decides, once."""
        latest = self.frames.latest
        still = latest is not None and self._moves_by_itself(latest)
        idle = [
            s for s in ran if s.verdict != "yes" and (still or s.verdict == "no" or not self._shows_effect(s))
        ]
        if len(idle) < MOST or any(same_label(action, one) for one in self._agreed) or self.task is None:
            return False
        if not self.task.insisted:
            self.task = replace(self.task, insisted=1)
            self._briefing.note(
                f"not sent again: {describe(action)} went out {len(ran)} times. Look whether it worked. If "
                "not, choose another way: another control, a key, the menu or open."
            )
            turn.ended, self._go_on = "look", True
        else:
            self._agreed = (*self._agreed, action)  # if it comes once more after the answer, that was a yes
            self._pause(f"I have {told(action)} {len(ran)} times. Shall I do it again?", self.runtime.publish)
        return True

    def _pause(self, question: str, publish: Publish) -> None:
        """Asks the person. :class:`~maximus_server.work.Worker` does it."""
        raise NotImplementedError

    def _is_for_another_screen(self, action: m.Action, frame: Frame) -> bool:
        latest = self.frames.latest
        checked = action.kind not in ("type", "key") and is_named(action)
        if checked or latest is None or frame is NO_PICTURE:
            return False
        ours = any(s.frame == frame.number and not s.action.draws for s in self._mine())
        return not ours and has_changed(frame, latest, action)

    def _start_clean(self) -> None:
        super()._start_clean()
        self._looked = False
        self._agreed = ()

    # ---- a step that changes nothing ----------------------------------------------------------

    def _tell_no_effect(self) -> bool:
        """Tells the model which of its steps left the screen as it was. "Done" only says that they ran.

        Whether the person has to help now, so that the model is not asked.
        """
        for step in self._mine():
            if step.idle or step.unsure or not self._left_all_as_it_was(step):
                continue
            out, stopped = self._may_be_out(step), self._may_have_stopped_it(step)
            unsure = out or stopped
            self.steps = {**self.steps, step.id: replace(step, idle=not unsure, unsure=unsure)}
            then = f"{MAY_BE_OUT} Otherwise take another way: a key, the menu, scrolling or another control"
            if stopped:
                still = "It moved before that and stands still now, so this may be what the step did"
                then = f"{still}. {MAY_BE_OUT}"
            self._briefing.note(f"{step.short} ran, but nothing shows yet. {then}")
        return self._look_at_misses()

    def _look_at_misses(self) -> bool:
        """What follows if one step after the other misses. :class:`~maximus_server.stuck.Stuck` does it."""
        raise NotImplementedError

    def _left_all_as_it_was(self, step: Step) -> bool:
        """Whether a step ran and no picture since then differs from the one before it.

        A program may need a moment, so this is not said too early: the model would do the same in another
        way, and it would happen twice. Not to send something again cannot be said too early.
        """
        if step.status != "done" or step.action.draws or step.missed or may_not_show(step.action):
            return False
        patience = self.options.after_step if self._may_be_out(step) else self.options.proof
        return self._now() >= step.ended + patience - 0.002 and not self._shows_effect(step)

    def _may_have_stopped_it(self, step: Step) -> bool:
        """Whether the screen moved by itself up to this step. "Stop" shows only in that nothing changes."""
        ended = [s.ended for s in self._mine() if s.id != step.id and s.ended and s.sent < step.sent]
        ours = max(ended, default=0.0) + self.options.after_step
        return self.frames.changes(max(ours, step.sent - 2 * self.options.proof), step.sent) >= MOVES

    def _hold_unseen(self, action: m.Action, same: list[Step], mine: list[Step], turn: Turn) -> bool:
        """Whether the model writes a step again that ran and has changed nothing that anybody could see.

        ``same`` are those of ``mine`` that are the same step. So is a click at the same place.
        """
        ran = [s for s in mine if s.status == "done" and (s in same or hits_the_same(s.action, action))]
        still = [s for s in ran if s.id in turn.unseen and not self._shows_effect(s)]
        if not still:
            return False
        self._too_soon |= {s.id for s in (*same, *still)}
        last = max(still, key=lambda s: s.ended)
        ran_there, until = last.action, last.ended + self.options.proof
        if action.kind == "type" or any(map(self._may_be_out, still)):
            self._wait_for_picture(action, ran_there)  # another way might write or send it a second time
        elif self._now() < until - 0.002:
            ended = turn.ended
            self._wait_for_effect(action, until, turn, ran_there)
            turn.ended = ended  # only the repeat is left out. A new step after it goes out
            self._awaited = (action, turn.frame) if turn.frame is not None else None
        elif any(s.unsure for s in still):
            self._wait_for_picture(action, ran_there)
        else:
            self._changed_nothing(action, turn, ran_there)
        return True

    def _was_asked_about(self, step: Step) -> bool:
        """Whether the person has heard that nothing shows of this step, and has answered.

        If the same comes once more after that, it was a yes. Not so for what may be out: they decide on it.
        """
        asked = step.status == "done" and step.sent < self._asked_at
        return asked and not self._shows_effect(step) and not self._may_be_out(step)

    def _wait_for_picture(self, action: m.Action, ran: m.Action | None = None) -> None:
        """Asks the model again with a newer picture. :class:`~maximus_server.work.Worker` does it."""
        raise NotImplementedError

    def _changed_nothing(self, action: m.Action, turn: Turn, ran: m.Action | None = None) -> None:
        """Has the model take another way. :class:`~maximus_server.stuck.Stuck` does it."""
        raise NotImplementedError

    # ---- steps that wait, or are left out ----------------------------------------------------

    def _overtaken(self, action: m.Action) -> bool:
        """Whether the person said something, since the model was asked, that this step must not ignore.

        While they speak, the work goes on, but for words that may stop or change it. A sentence that is
        finished is read first, in whatever language it is.
        """
        if self.task is None:
            return False
        if not self._way_out.allows(action):
            return True
        if self._briefing.was_told_all(self._transcript, self.task.utterances):
            return False
        unread = self._briefing.unread(self._transcript, self.task.utterances)
        finished = tuple(u for u in self.task.utterances if u not in self._open)
        return may_limit(unread) or not self._briefing.was_told_all(self._transcript, finished)

    def _too_early(self, action: m.Action, turn: Turn) -> bool:
        """Whether the model may only complete a text that its picture shows a part of.

        What follows such a text in the same answer waits too: Return would send what is there. It may type
        into the same field twice in one answer, or after it has done something else.
        """
        if action.draws or self._older_runs():
            return False
        if action.kind == "type" and all(wrote.target == action.target for wrote in turn.wrote):
            since = self._now() - self.options.proof + 0.002  # no picture may ever come
            typed = (s for s in self._mine() if s.id in turn.unseen and s.action.kind == "type")
            # If a picture shows it by now, this answer is from before that one, however slow it was.
            fresh = [s.action for s in typed if self._runs(s) or s.ended > since or self._shows(s)]
            # The same text again is no rest of it. Only that is left out then, by :meth:`_repeats`.
            whole = any(same_label(action, earlier) for earlier in fresh)
            into_it = any(earlier.target == action.target for earlier in fresh)
            turn.unread = turn.unread or (into_it and not whole)
        if not turn.unread:
            return False
        turn.held += 1
        self._blind = max(1, self._blind)  # with the same picture, it would only write the same again
        self._go_on = True
        self._briefing.note(
            f"not sent yet: {describe(action)}. The picture did not show yet what was typed before. "
            "Look at the newest one, and write what is still missing."
        )
        return True

    def _hold_doubtful(self, action: m.Action) -> bool:
        """Leaves a step to the model once more, if the person perhaps said not to do it."""
        if not self._gate.doubts(action, self._refused_verbs()):
            return False
        self.counters["held_doubtful"] += 1
        self._briefing.note(
            f"not sent yet: {describe(action)}. The person may have said not to. Read their words again. "
            "Write the step again only if they want it. Ask if you are not sure."
        )
        self._go_on = True
        return True

    def _block(self, action: m.Action, reason: str, why: str) -> None:
        self.counters["blocked"] += 1
        self.counters[f"blocked_{reason}"] += 1
        self._told_no = reason in ("forbidden", "refused")
        self._gate.turned_down(action)
        self._briefing.note(f"not done: {describe(action)}: {why}.")

    def _drop_queue(self, why: str = "more was said") -> None:
        dropped, self._gate.queue = self._gate.queue, []
        for action, _ in dropped:
            self._briefing.note(f"not sent, because {why}: {describe(action)}.")
        if dropped:
            self._not_done()

    def _still_waits(self, action: m.Action, turn: Turn) -> bool:
        """Whether this step waits already and the model names it again. Its control may have moved."""
        if not any(same_place(action, waiting) for waiting in turn.queued):
            alike = [q for q in self._gate.queue if same_label(action, q[0])]
            if len(alike) != 1 or not any(alike[0][0] is waiting for waiting in turn.queued):
                return False
            if any(same_place(alike[0][0], again) for again in turn.again):
                return False  # there are two of that name
            self._gate.queue = [
                (action, turn.frame or q[1]) if q is alike[0] else q for q in self._gate.queue
            ]
        turn.again = (*turn.again, action)
        return True

    def _keep_named(self, turn: Turn) -> None:
        """Drops the waiting steps that the model did not name again after it had read newer words."""
        dropped = [
            action
            for action, _ in self._gate.queue
            if any(action is old for old in turn.queued)
            and not any(same_place(action, a) for a in turn.again)
        ]
        self._gate.queue = [q for q in self._gate.queue if not any(q[0] is action for action in dropped)]
        for action in dropped:
            self._briefing.note(f"not sent, because more was said: {describe(action)}.")
        if dropped:
            self._not_done()

    def _not_done(self) -> None:
        """A step was left out, so an end that counted on it no longer holds."""
        if self._finishing is not None or self._was_done is not None:
            self._finishing = self._was_done = None
            self._go_on = True
