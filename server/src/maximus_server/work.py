"""The working half of a session: asks the model, sends its steps, and checks what they did."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import replace

from . import messages as m
from .announcer import short_title
from .conversation import Part
from .gate import NO_PICTURE
from .guiding import Guided
from .hearing import must_finish
from .intent import Watchful
from .lines import FAULTS, BadLine, Line, LineAssembler, parse_line, shape_of, was_step
from .mending import mended
from .models import End, ModelError
from .planner import TaskPlan
from .references import spelled
from .rules import may_limit, needs_finished_speech
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .tasks import Step, describe, ends_with, leaves, same_place
from .trying import AIMS, but_first, what_ran

log = logging.getLogger("maximus.session")

REFUSED = "You said no to that before. Ask for it by its name if you want it now."
NO_STEP = "could not work out the next step."
NO_MODEL = "I cannot reach the model right now."
#: The words were clear. Without a picture no step can be sent, so asking for other words would mislead.
NO_SCREEN = "I cannot see your screen. Press Continue in the bar, or allow Screen Recording."
DEVICE_GIVES_UP = 75.0  #: After so long without news of a request, the device closes it by itself.
DECIDE = (
    "The person has finished speaking, so do not wait. If everything is done, answer done. "
    "If not, go on, or answer ask or ignore."
)


class Worker(Guided, Watchful):
    """State and work of one session. :class:`~maximus_server.session.LiveSession` adds the inputs."""

    _start_over = ""  #: What the model is told when it looks at the request afresh. Empty: it does not.
    _look: object | None = None  # a question that is forgotten if nothing comes of it
    _sharp_parts: Callable[[], tuple[Part, ...]]  # what it returns goes to the model too. feed.py has it

    def _change(self, title: str, *, kind: str = "changed") -> None:
        """A real change: the device drops what is waiting, and the model starts again from here."""
        if self.task is None:
            return
        self.task = replace(self.task, title=short_title(title), failed_checks=0, misses=0)
        self._raise_rev(kind, "The request changed. Steps that had not run are dropped.", text=title)
        self._change_told = True

    def _raise_rev(self, kind: str, note: str, **detail: str) -> None:
        """Has the device drop every step that it has not finished. It answers for each of them."""
        task = self.task
        if task is None:
            return
        self.task = replace(task, rev=task.rev + 1)
        self._finishing = self._was_done = None
        self._gate.queue = []
        self.log.add(kind, task.id, self.task.rev, **detail)
        self._briefing.note(note)
        self._last_end = "wait"
        self._replace_work("changed")
        if task.announced:
            # With "listening", the device would drop nothing.
            waits = task.state == "listening" and any(self._runs(s) for s in self._mine())
            self._announce(state="working" if waits else None)
        self._maybe_check()  # a step may still wait for a look, and that check was cancelled just now

    @property
    def is_open(self) -> bool:
        """Whether a request is open, or the model works for this session."""
        at_work = self._working or self._checking or self._tidying
        return self.task is not None or at_work or self._asks.is_any_open(self._now() - DEVICE_GIVES_UP)

    # ---- work --------------------------------------------------------------------------------

    def _replace_work(self, why: str) -> None:
        """Stops the current answer here and now, and tells the runtime to cancel its task."""
        self._close_turn()
        self._turns += 1
        self._working = self._checking = False
        task = self.task
        self.runtime.replace_intent(
            {
                "epoch": self.epoch,
                "task": task.id if task else None,
                "rev": task.rev if task else 0,
                "turn": self._turns,
                "why": why,
            }
        )

    def _poke(self) -> None:
        """Wakes the work, or starts it."""
        self._wake.set()
        if not self._working and self.task is not None and not self._rests:
            self._working = True
            self.runtime.start_work(self._turns)

    async def work(self, turn: int, publish: Publish) -> None:
        """Asks the model whenever there is something new, until the request ends or changes.

        ``publish`` belongs to this piece of work, so the runtime can refuse what it sends once the
        request has changed.
        """
        try:
            while turn == self._turns and self.task is not None:
                delay = self._delay()
                if delay is not None and delay <= 0:
                    await self._ask(turn, publish)
                    continue
                self._wake.clear()
                try:
                    async with asyncio.timeout(delay):
                        await self._wake.wait()
                except TimeoutError:
                    self._release()
        except Exception:
            if turn == self._turns:  # a fault of ours. The screen must not stay on because of it
                self._close_turn()
                self._fail("Something went wrong here. Please try again.", self.runtime.publish, rule="fault")
            raise
        finally:
            if turn == self._turns:
                self._working = False

    def _delay(self) -> float | None:
        """Seconds until the model should be asked: 0 for now, ``None`` for when something happens."""
        now = self._now()
        if self.task is None or self._rests or self._way_out.waits:
            return None
        if self._look_after is not None:
            self._note_waits(look=self._look_until - now)
            return max(0.001, self._look_until - now)
        if self._sees_nothing_new():
            self._note_waits(nothing_new=1.0)
            return None if self._failure is not None else max(0.001, self._until_unseen())
        if self._failure is not None and not self._briefing.has_new_text(
            self._transcript, self.task.utterances
        ):
            return None  # it is over once the person has finished. Only new words can change that
        words = self._briefing.has_words(self._transcript, self.task.utterances)
        due: list[float] = []
        if words and self._ready:
            due.append(0.0)
        elif words and self._speaking and not any(map(must_finish, map(self._transcript.text, self._open))):
            due.append(self._last_words + self.options.pause - now)
        if self._go_on and self._finishing is None and not self._undecided():
            waits = (self._until_seen(now), self._until_newer(), self._until_last_shows(now))
            self._note_waits(seen=waits[0], newer=waits[1], last_shows=waits[2], rest=self._rest_until - now)
            due.append(max(*waits, self._rest_until - now))
        if self._nudge_at is not None and not self._speaking:
            due.append(self._nudge_at - now)
        due += self._more_due(now)
        if not due:
            self._note_waits(
                no_cause=1.0, undecided=float(self._undecided()), finishing=float(self._finishing is not None)
            )
            return None
        # Without a picture of the last step, the model may do it again, or add the rest of a text once more.
        number, seen = self._asks.wait_for_number(now), self._until_seen(now, words=True)
        self._note_waits(due=min(due), number=number, seen_words=seen)
        delay = max(0.0, min(due), number, seen)
        if not self._has_current_picture():
            self._note_waits(first_picture=self.task.started + self.options.first_picture - now)
            delay = max(delay, self.task.started + self.options.first_picture - now)
        return delay

    #: The shapes of the lines that were dropped from the answer under way. No word of them.
    _dropped_shapes: tuple[str, ...] = ()

    #: What put the next question off, by name, and since when. Names only: for the log of a question.
    _waited_for: dict[str, float] = {}  # noqa: RUF012  it is replaced, never changed

    def _note_waits(self, **waits: float) -> None:
        """Remembers which waits hold the next question, from the first time each did."""
        new = {
            name: self._now() for name, wait in waits.items() if wait > 0.02 and name not in self._waited_for
        }
        if new:
            self._waited_for = {**self._waited_for, **new}

    def _take_waits(self) -> str:
        """What held this question and for how long, longest first. Then it starts anew."""
        waited, self._waited_for = self._waited_for, {}
        now = self._now()
        long = sorted(
            ((now - since, name) for name, since in waited.items() if now - since > 0.05), reverse=True
        )
        return ", ".join(f"{name} {held * 1000:.0f} ms" for held, name in long) or "nothing"

    def _ask_how_to_begin(self) -> bool:
        """Asks once instead of ending a request that nothing was tried for. ``False`` if that was done."""
        raise NotImplementedError

    def _leads_nowhere(self, action: m.Action, turn: Turn) -> bool:
        """Whether this step was tried in vain before. :class:`~maximus_server.stuck.Stuck` says so."""
        raise NotImplementedError

    def _repeats(self, action: m.Action, turn: Turn) -> bool:
        """Whether the model asks for a step again only because it has not seen the first one work.

        A step may come as often as the task needs, as long as the one before it had an effect or was at
        another place. A key or a scroll may come several times in one answer. That is on purpose, and so is a
        click with other steps in between, as on the keys of a calculator.
        """
        if self._still_waits(action, turn):
            self._keep_picture(action, turn)
            return True
        several = action.kind in ("key", "scroll")
        twice = not several and any(same_place(action, wrote) for wrote in turn.wrote)
        if twice and not self._is_next(action, turn.wrote[-1]):
            turn.twice += 1
            self._briefing.note(
                f"not sent: {describe(action)} was twice in one answer, and nothing after it was sent. Look "
                "at what the first one did. Write it again if one was not enough."
            )
            turn.ended = "look"  # what follows may count on it, such as a text for another field
            self._go_on = True
            return True
        if self._older_runs():
            return False  # it is held, and planned again if that one ran
        if (ran := self._ran_before(action, turn)) is not None:
            return self._hold_serious(action, ran, turn)
        missed = self._missed_before(action, turn)
        until = max((s.ended + self.options.proof for s in missed), default=0.0)
        if self._now() < until - 0.002:
            self._wait_for_effect(action, until, turn)
            return True
        mine = [s for s in self._mine() if not (s.action.draws or s.missed or self._was_dropped(s))]
        mine = [s for s in mine if not (twice and s.sent >= turn.at)]
        moved = self._moved(action, turn, mine)
        same = [
            s for s in self._may_repeat(action, mine, turn) if same_place(action, s.action) or s.id in moved
        ]
        same = [s for s in same if s not in missed]
        # A picture from the middle of the typing shows a part of it, so it does not count as one of the step.
        new = [s for s in mine if s.id in turn.unseen or not self._shows(s)]
        same += [s for s in new if ends_with(s.action, action) and s not in same]
        if len(missed) >= AIMS:
            self._changed_nothing(action, turn)
            return True
        if self._hold_unseen(action, same, [s for s in mine if s not in missed], turn):
            return True
        if any(s.id in turn.unseen or (self._runs(s) and not several) for s in same):
            self._too_soon |= {s.id for s in same}
            return True
        done = [s for s in same if s.status == "done"]
        if not several and turn.at < (until := self._until_told_apart(done)) - 0.002:
            self._too_soon |= {s.id for s in same}
            self._wait_for_effect(action, until, turn)
            return True
        return self._needs_a_look(action, done, turn, moved)

    @staticmethod
    def _is_next(action: m.Action, before: m.Action) -> bool:
        """Whether a step that was in the same answer already is a new one because of the step ``before`` it.

        A click is, after anything else. A text is after a key that has left the field, as in a table. Return
        may have sent the text, so it does not count here.
        """
        if action.kind == "type":
            return leaves(before, action)
        return action.kind == "click" and not same_place(action, before)

    def _pause(self, question: str, publish: Publish) -> None:
        """Nothing is asked of the model or sent until the person has answered."""
        self._drop_queue("the person is asked first")
        self._go_on, self._nudge_at = False, None
        if self.task is not None and self.task.state == "asking" and self._question:
            return  # the person has a question already
        self.counters["paused"] += 1
        if self._turn is not None:
            self._turn.ended = "ask"
        self._last_end = "ask"
        self._end_turn("ask", question, publish)

    def _wait_for_picture(self, action: m.Action, ran: m.Action | None = None) -> None:
        """The model cannot see yet that a step is done. It is asked again later, but not for ever."""
        self._blind += 1
        self._briefing.note(f"{what_ran(action, ran)}, but your picture did not show it yet.")
        if self._blind > self.options.max_model_errors:
            self._give_up(
                "I cannot see whether it worked. Please have a look.", self.runtime.publish, rule="unseen"
            )

    async def _ask(self, turn: int, publish: Publish) -> None:
        if await self._make_room():
            return  # something may have changed meanwhile
        task = self.task
        if task is None:
            return
        if not task.announced and self._asks.is_hopeless(task.utterances):
            self._refuse_unnumbered()
            return
        if self._tell_no_effect():
            return
        self._make_short()
        if self._start_over:
            self._briefing.note(self._start_over)
            self._start_over = ""
        if not self._starts():
            return
        self._failure = None
        self._alone += 1
        reread = False
        if self._briefing.has_new_text(self._transcript, task.utterances):
            self._alone = self._checks_alone = 0
            self._doubt_done()  # what was finished before did not include these words
            reread = bool(self._gate.queue)
            for action, _ in self._gate.queue:
                self._briefing.note(f"not sent yet: {describe(action)}. Write it again if it still holds.")
        elif self._alone + self._checks_alone >= self.options.max_alone:
            self._ready = frozenset()
            self._briefing.know_all_ends(self._transcript, task.utterances)
            self._pause("This takes longer than I expected. Shall I go on?", publish)
            return
        if self._nudge_at is not None and self._now() >= self._nudge_at - 0.002:
            self._nudged = True
            self._briefing.note(self._decide)
        self._nudge_at, self._rest_until, self._waits_for_last = None, 0.0, False
        if self.task is not None and (plan := self.task.plan) is not None:
            if plan.revision != self.task.rev:
                self.task = replace(self.task, plan=None)
                self._checkpoint = False
                self._briefing.note(
                    "The request changed. Make a new plan and verify its outcomes afresh. "
                    "Do not repeat irreversible actions."
                )
            else:
                self._briefing.note(plan.summary())
        self._note_what_is_unseen()
        self._tell_mode()
        parts = self._briefing.compose(
            self._transcript, task.utterances, self.frames, self._trail, self._read_already()
        )
        self.conversation = self.conversation.add("user", *self._as_shown(parts), *self._sharp_parts())
        self._gate.told()
        queued = tuple(action for action, _ in self._gate.queue)
        read = tuple(u for u in task.utterances if self._briefing.knows(u))
        current = Turn(
            self.frames.latest, self._go_on, [], read, queued, reread, unseen=self._unseen(), at=self._now()
        )
        self._turn = current
        self._ready, self._go_on = frozenset(), False
        self._asked_with = self.frames.seen
        self.counters["asked"] += 1
        lines, wrote = LineAssembler(), False
        try:
            async with aclosing(self._pieces()) as pieces:
                async for piece in pieces:
                    if turn != self._turns:
                        return
                    current.silent = False
                    wrote = wrote or (isinstance(piece, str) and not piece.isspace() and piece != "")
                    whole = (
                        lines.finish(complete=piece.complete) if isinstance(piece, End) else lines.feed(piece)
                    )
                    if isinstance(piece, End):
                        self._count_use(piece)
                    for line in whole:
                        if current.ended:
                            break
                        step = self._spelled_or_raw(line, current)
                        await self._hear_if_again(step, current)
                        await self._weigh_intent(step, current)
                        if turn == self._turns:
                            self._read(line, current, publish)
                        if turn != self._turns:
                            return
                    if current.ended:
                        break
            if not wrote and not current.ended:
                raise ModelError("the model answered with nothing")  # which is not the same as "wait"
        except ModelError as error:
            if turn == self._turns:
                await self._model_failed(error, publish)
            return
        self._drop(current, "too_long", lines.too_long)
        self._drop(current, "cut_off", lines.cut_off)
        self._after(current)
        self._maybe_check()  # one may have waited for this answer

    @property
    def _decide(self) -> str:
        """What a model is told that waits although nothing more will be said."""
        return DECIDE

    def _more_due(self, now: float) -> list[float]:
        """Other reasons to ask the model, in seconds from now."""
        return []

    def _starts(self) -> bool:
        """Before every question. ``False`` if it is not to be asked."""
        return True

    async def _make_room(self) -> bool:
        """Ends what the model server does besides, before a question. ``True`` if that took time."""
        return False

    def _read_already(self) -> Frame | None:
        """The newest picture, if the model server has read it right after this conversation."""
        return None

    async def _pieces(self) -> AsyncGenerator[str | End, None]:
        """What the model writes. However it breaks or gets stuck, that becomes a ``ModelError``."""
        stream = self._model.stream(self.conversation, max_tokens=self.options.max_tokens)
        async with aclosing(stream) as pieces:
            while True:
                try:
                    async with asyncio.timeout(self.options.stalled):
                        piece = await anext(pieces)
                except StopAsyncIteration:
                    return
                except ModelError:
                    raise
                except TimeoutError:
                    raise ModelError("the model stopped answering") from None
                except Exception as error:  # its text could hold what the person said
                    raise ModelError(f"the model client broke: {type(error).__name__}") from None
                yield piece

    def _count_use(self, end: End) -> None:
        self.counters["prompt_tokens"] += end.prompt_tokens or 0
        self.counters["cached_tokens"] += end.cached_tokens or 0
        self.counters["output_tokens"] += end.output_tokens or 0
        self.counters["thought"] += end.thought

    def _close_turn(self) -> None:
        """Keeps what the model really got across, so that the conversation stays true."""
        turn, self._turn = self._turn, None
        if turn is not None and turn.lines:
            self.conversation = self.conversation.add("assistant", "\n".join(turn.lines))
        if turn is not None and turn.reread and not turn.complete:
            self._drop_queue()  # nobody has said that these steps still hold after the newer words

    def _drop(self, turn: Turn, reason: str, count: int = 1) -> None:
        if count:
            turn.dropped += count
            turn.faults = (*turn.faults, reason)
            self.counters["dropped"] += count
            self.counters[f"dropped_{reason}"] += count

    def _after(self, turn: Turn) -> None:
        """Decides what an answer leads to once it is complete."""
        turn.complete = True
        self._close_turn()
        self._change_told = False
        unsent = turn.blocked or turn.late or turn.dropped or turn.twice or turn.held
        broken = turn.ended == "done" and bool(unsent)
        if turn.ended == "done" and not broken:
            self._take_done(m.Reply(turn.reply))
        nothing = turn.is_empty
        if not turn.ignored:
            if self.task and not self._briefing.has_new_text(self._transcript, self.task.utterances):
                self._was_done = None  # the newer words were for us
                self._asks.accept(turn.read)
                self._answer_asks()
            if turn.reread:
                self._keep_named(turn)
        self._last_end = "wait" if nothing else turn.ended
        if turn.dropped:
            why = "; ".join(dict.fromkeys(FAULTS[one] for one in turn.faults))
            self._briefing.note(f"{turn.dropped} line(s) were not in the format and were dropped: {why}.")
        repeats = turn.inputs and not turn.wrote and turn.ended in (None, "look")
        if (turn.inputs or turn.shown or turn.ended not in (None, "wait")) and not (broken or repeats):
            self._errors = 0
        if broken:
            self._refuse_done(turn)
        elif turn.ended == "wait" or nothing:
            self._must_decide()
        elif turn.ended is None:
            self._after_open_end(turn)
        self._release()
        if self._gate.queue and not self._speaking and self._speech.cut and not self._speech.was_asked():
            self._ask_to_repeat()
        self._settle()
        self._maybe_tidy()

    def _ask_to_repeat(self) -> None:
        """Asks for the missing part of a sentence. :class:`~maximus_server.session.LiveSession` does it."""
        raise NotImplementedError

    def _refuse_unnumbered(self) -> None:
        """Drops words of no open request. :class:`~maximus_server.session.LiveSession` does it."""
        raise NotImplementedError

    def _take_done(self, reply: m.Reply) -> None:
        """The model says that it is finished. That still has to be checked."""
        if self.task is None:
            return
        self._checkpoint = self.task.plan is not None and self.task.plan.current is not None
        # Words that came while the model was writing are not done yet. It reads them next.
        if self._briefing.has_new_text(self._transcript, self.task.utterances):
            self._was_done = reply  # unless they turn out to be for someone else
        else:
            self._finishing = reply

    def _refuse_done(self, turn: Turn) -> None:
        """A step of this answer was not sent, so its ``done`` cannot be true."""
        self.counters["done_refused"] += 1
        self._briefing.note("not finished: not every step of that answer was sent.")
        if turn.blocked or turn.dropped or turn.twice:
            self._try_again()
        else:
            self._go_on = True  # newer words came in between

    def _gets_a_newer_picture(self) -> bool:
        """Whether the model has only waited or failed for want of the picture after a step that did not fit.

        It is asked again with that picture. :class:`~maximus_server.stuck.Stuck` does it.
        """
        raise NotImplementedError

    def _must_decide(self) -> None:
        """The model waits. Once the person has finished, that must not go on for ever."""
        if self.task is None or self._speaking or self._undecided() or self._gate.queue:
            return
        if self.task.state == "asking" and self._question:
            return  # it is the person's turn
        if self._gets_a_newer_picture():
            return
        if self._mine() or self._nudged:
            self._briefing.note(self._decide)
            self._try_again(about_step=True)
        else:
            # More may follow: "make this a ..." and then, after a breath, "bar chart".
            self._nudge_at = max(self._now(), self._last_words + self.options.patience)

    def _after_open_end(self, turn: Turn) -> None:
        """The answer had no closing line, such as ``done``."""
        if turn.inputs:
            if not (turn.wrote or self._go_on or self._undecided() or self._gate.queue):
                self._try_again(about_step=True)  # it only wrote again what is done, and nothing else comes
            return  # the results come next
        if turn.shown:
            self._finishing = self._finishing or m.Reply("")
        elif turn.blocked or turn.dropped or turn.noted:
            self._try_again()
        elif turn.ignored and turn.had_steps_to_go:
            self._go_on = True
        elif turn.ignored and self._finishing is None and self.task and self.task.state != "asking":
            self._must_decide()

    def _try_again(self, *, about_step: bool = False) -> None:
        """Asks once more after an answer that led nowhere, but not for ever.

        ``about_step`` is true if the model has nothing more to do, as far as anybody knows.
        """
        self._errors += 1
        if self._errors < self.options.max_model_errors:
            self._go_on = True
        else:
            unclear = REFUSED if self._told_no else "I did not understand that. Please say it another way."
            if self.frames.latest is None:
                unclear = NO_SCREEN
            elif not self._mine() and not self._told_no and self._ask_how_to_begin():
                return
            self._give_up(
                but_first(self._mine(), NO_STEP) if self._mine() and not self._told_no else unclear,
                self.runtime.publish,
                about_step=about_step and not self._told_no,
                rule="no_answer",
            )

    async def _model_failed(self, error: ModelError, publish: Publish) -> None:
        self._close_turn()
        self._errors += 1
        self.counters["model_errors"] += 1
        log.warning("%s", error)
        if not error.again or self._errors >= self.options.max_model_errors:
            self._fail(error.tell or NO_MODEL, publish, rule="no_model")
            return
        self._go_on = True
        await asyncio.sleep(max(error.after, 0.2 * 2**self._errors))

    # ---- what the model answers --------------------------------------------------------------

    def _read(self, raw: str, turn: Turn, publish: Publish) -> None:
        if self._reads_mode(raw, turn):
            return
        try:
            line = parse_line(self._spelled(raw, turn))
        except BadLine as bad:
            self._drop(turn, bad.reason)
            self._dropped_shapes = (*self._dropped_shapes, shape_of(raw))
            turn.lost = turn.lost or was_step(raw)
            return
        turn.lines.append(raw)
        self.counters["lines"] += 1
        if line.action is not None:
            self._asks.accept(turn.read)  # it would have said that they were not for us
            self._propose(line.action, turn, publish)
            return
        self._say_or_end(line, turn, publish)

    def _spelled(self, raw: str, turn: Turn) -> str:
        """The line with the place and name of each control that it gives by reference, as they are now."""
        raw = mended(raw, self._clicked_last())
        whole, turn.placed = spelled(raw, self._briefing.references, self.frames, turn.frame)
        return whole

    def _clicked_last(self) -> m.Target | None:
        """The control of the newest click of this request, for a text that names no field."""
        clicks = [s.action.target for s in self._mine() if s.action.kind == "click" and s.action.target]
        return clicks[-1] if clicks else None

    def _spelled_or_raw(self, raw: str, turn: Turn) -> str:
        """The same for a first look at a line. What is wrong with it is found when it is read."""
        try:
            return self._spelled(raw, turn)
        except BadLine:
            return raw

    def _keep_picture(self, action: m.Action, turn: Turn) -> None:
        """A waiting step, written again because its control moved, needs the picture of the new place."""
        if turn.placed is not None:
            seen = turn.placed
            self._gate.queue = [(a, seen if a is action else frame) for a, frame in self._gate.queue]

    def _say_or_end(self, line: Line, turn: Turn, publish: Publish) -> None:
        text = line.text or ""
        if line.verb == "ignore":
            if self._ignore():
                turn.ignored = True
            else:
                turn.blocked += 1
                self._briefing.note("not ignored: the person typed this to you.")
            return
        if self.task is None:
            turn.ended = line.verb
            return
        if line.verb == "plan":
            try:
                candidate = TaskPlan.parse(
                    text, self.task.rev, self.frames.latest.number if self.frames.latest else None
                )
                old = self.task.plan
                if old is not None and old.revision == self.task.rev:
                    candidate = old.revised(candidate)
                self.task = replace(self.task, plan=candidate)
                self._briefing.note(candidate.summary())
                turn.noted += 1
            except ValueError as error:
                self._briefing.note(str(error))
                turn.blocked += 1
            return
        if line.verb == "checkpoint":
            if self.task.plan is None or self.task.plan.current is None:
                self._briefing.note(
                    "No current objective. Continue with the request or use done for the final check."
                )
                turn.noted += 1
                return
            turn.ended = "done"
            turn.reply = ""
            return
        if line.verb == "say":
            turn.shown += 1
            self._said = (*self._said, text)[-20:]
            self._say(m.Reply(text), publish, read=turn.read)
        elif line.verb == "remember":
            turn.noted += 1
            self.log.add("remembered", self.task.id, self.task.rev, text=text)
        elif line.verb == "title" or (
            # The change is already known, or there is nothing yet that it could change.
            line.verb == "change" and (self._change_told or not self.task.announced)
        ):
            self.task = replace(self.task, title=short_title(text), named=True)
            if self.task.announced:
                self._announce(publish)
        else:
            turn.ended, turn.reply = line.verb, text
            self._end_turn(line.verb, text, publish)

    def _end_turn(self, verb: str, text: str, publish: Publish) -> None:
        if self.task is None:
            return
        if verb == "wait":
            if not self.task.announced and self._speaking:
                self._announce(publish, state="listening")
        elif verb == "ask":
            self._finishing = self._was_done = None  # not finished after all
            self._question = self._put = text
            self._announce(publish, state="asking")
            self._say(m.Reply(text), publish)
        elif verb == "fail":
            if self._may_still_show():
                self._ask_with_newer()
            elif not self._gets_a_newer_picture():
                self._give_up(text, publish, about_step=False, rule="model")
        elif verb == "change":
            self.counters["model_changes"] += 1
            self._change(text, kind="restated")
            self._go_on = True
            self._poke()

    def _ignore(self) -> bool:
        """The newest words were for someone else. Not so if they were typed.

        That covers only what the model has read. If the sentence went on since, it decides again.
        """
        task = self.task
        if task is None:
            return True
        told = [u for u in task.utterances if self._briefing.knows(u)]
        last = self._transcript.get(self._transcript.newest_last(told)[-1]) if told else None
        if last is None or last.typed:
            return False
        if self._briefing.unread(self._transcript, (last.id,)):
            self.counters["ignored_early"] += 1
            self._briefing.note("not ignored yet: that sentence went on. This is all of it so far.")
            # Its rest alone, after words that the model has left out, would look like a part of the request.
            self._briefing.forget_utterance(last.id)
            return True
        self._transcript.mark_aside(last.id)
        self.counters["ignored"] += 1
        self._leave_out(last.id)
        return True

    def _leave_out(self, utterance: str) -> None:
        """Takes words that were not for us out of the request, and ends it if nothing is left."""
        self._put_aside(utterance)
        self._gate.not_for_us(utterance)
        self._speech.not_for_us(utterance)
        self._way_out.not_for_us(utterance)
        self._briefing.forget_utterance(utterance)
        self._asks.leave_out(utterance)
        if self.task is not None:
            rest = tuple(u for u in self.task.utterances if u != utterance)
            noes = self.task.noes
            if utterance in self.task.utterances and may_limit(self._transcript.text(utterance)):
                noes = (*noes, utterance)  # the model may be wrong about who "don't" was for
            self.task = replace(self.task, utterances=rest, noes=noes)
            if not rest:
                self._dismiss()
                self._end_task("left_out")
            else:
                self._go_on_without(self._finishing or self._was_done)
        self._answer_asks()
        self._release()
        self._settle()
        self._maybe_check()

    def _put_aside(self, utterance: str) -> None:
        """Nobody waits for the end of these words now."""
        self._shut(utterance)

    def _go_on_without(self, done: m.Reply | None) -> None:
        """Earlier work goes on after side talk: to its end, or from where the model stopped to listen."""
        self._finishing, self._was_done = done, None
        if done is None and self._last_end != "ask":
            self._go_on = True

    def _propose(self, action: m.Action, turn: Turn, publish: Publish) -> None:
        blocked = self.counters["blocked"]
        self._consider(action, turn, publish)
        if self.counters["blocked"] > blocked:
            turn.blocked += 1
        elif action.draws:
            turn.shown += 1
        else:
            turn.inputs += 1

    def _consider(self, action: m.Action, turn: Turn, publish: Publish) -> None:
        """Sends an action, keeps it for later, or blocks it."""
        if self.task is None:
            return
        seen = turn.placed or turn.frame
        objection = self._gate.objection(action, seen, self._refused_verbs())
        frame, waits = seen or NO_PICTURE, (self._blind, self._rest_until)
        if objection is not None:
            self._block(action, *objection)
        elif self._keep_to_mode(action, frame, publish):
            pass  # the request is not one to be carried out, and the model was told so
        elif self._hold_doubtful(action):
            turn.held += 1
        elif self._overtaken(action):
            turn.late += 1
            self.counters["late"] += 1
            self._briefing.note(f"not sent, because more was said: {describe(action)}.")
        elif self._too_early(action, turn):
            self.counters["held_typing"] += 1
        elif self._look_first(action, frame, turn.wrote[-1] if turn.wrote else None):
            turn.late += 1
        elif self._leads_nowhere(action, turn):
            self.counters["blocked_worn_out"] += 1
        elif self._repeats(action, turn):
            self.counters["blocked_repeat"] += 1
            if turn.ended is not None:
                return  # the person is asked
            self._go_on = not turn.queued  # once the first one can be seen
            if not turn.queued and not needs_finished_speech(action):
                # It may want the same once more, as in "next, and next again". For a step like "Send" that is
                # too unlikely to ask, and the check still has to find that the request is finished.
                turn.held += 1
                self._waits_for_last = True
                if (self._blind, self._rest_until) == waits:  # else the model has been told why
                    self._briefing.note(
                        f"not sent again: {describe(action)} was already under way when you wrote this. Look "
                        "at what came of it. Write it again only if one more is needed."
                    )
        else:
            if not action.draws:
                self._finishing = self._was_done = None  # an earlier "done" did not count on this step
                turn.wrote = (*turn.wrote, action)
                self._told_no = False
            held = not action.draws and self._older_runs()
            # It is asked first, because it notes which words the model knew when it wrote the step.
            if self._must_hear_all(action, frame) or held or self._gate.queue:
                self._gate.queue.append((action, frame))
            else:
                self._send(action, frame, publish)

    def _release(self) -> None:
        """Sends steps that waited for the end of a sentence, if they still hold."""
        if self._look_after is not None and self._now() >= self._look_until - 0.002:
            self._stop_looking()
        if self._sees_nothing_new():
            if self.task is not None and self._until_unseen() <= 0.002:
                self._fail(
                    "I cannot see your screen any more. Please try again.",
                    self.runtime.publish,
                    rule="no_picture",
                )
            return
        if self._way_out.closed or not self._gate.queue or self.task is None:
            return
        if self._turn is not None and self._turn.reread:
            return  # the model is reading newer words, and may drop them
        unread = self._briefing.has_new_text(self._transcript, self.task.utterances)
        unread = unread and not self._only_waited()
        if unread and not self._speaking:
            self._drop_unsure()
        if self._older_runs():
            return
        while self._gate.queue and not self._stays(*self._gate.queue[0], unread):
            action, frame = self._gate.take()
            objection = self._gate.objection(action, frame, self._refused_verbs())
            if objection is not None:
                self._block(action, *objection)
                self._not_done()
                self._go_on = True
            elif self._hold_doubtful(action) or self._look_first(action, frame):
                self._not_done()
            else:
                self._send(action, frame, self.runtime.publish)

    def _only_waited(self) -> bool:
        """Whether new words do not hold the first step that waits. :class:`.halting.Halter` knows."""
        return False

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        if self.task is None:
            return
        if not self._way_out.allows(action):
            self._briefing.note(f"not sent, because the person has to say more: {describe(action)}.")
            return
        if self._off_intent(action, frame, publish):
            return  # it is not what the person asked for, as far as their words tell. They are asked
        still_asks = action.draws and self.task.state == "asking"  # a drawing does not answer the question
        if not self.task.announced or not (still_asks or self.task.state == "working"):
            self._question = ""  # it went on without an answer
            self._announce(publish, state="working")
        elif not self._way_out.named(self.epoch, self.task.id, self._asks.current):
            self._announce(publish)
        name = self._ids.action()
        step = Step(
            name, m.Ids.short(name), self.task.id, self.task.rev, action, frame.number, sent=self._now(),
            partial=self._unfinished, answer=self.counters["asked"],
        )  # fmt: skip
        if action.ids is not None:
            known = {s.short: s.id for s in self.steps.values()}
            action = replace(action, ids=tuple(known.get(i, i) for i in action.ids))
        ask = self._asks.current
        message = m.action_message(
            self.epoch, self.task.id, self.task.rev, name, frame.number, frame.display, action,
            from_partial=self._from_half, ask=ask,
        )  # fmt: skip
        self._asks.sent(ask)
        self._gate.sent(action)
        self._remember_words(name)
        if self._is_checked_at_once(action):
            self._wanted_again |= {name}
        self._looked = False
        self.steps = {**self.steps, name: step}
        self.counters["actions"] += 1
        self.log.add("step", self.task.id, self.task.rev, step=step.short, what=describe(action))
        if not action.draws:
            self._briefing.note(f"{step.short} is {describe(action)}")
        self._way_out.send_step(action, message, publish)
        self._pin()
