"""The working half of a session: asks the model, sends its steps, and checks what they did."""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing
from dataclasses import replace

from . import messages as m
from .announcer import short_title
from .checker import GOAL, UNSURE, Verdict
from .conversation import Conversation
from .gate import NO_PICTURE
from .hearing import must_finish
from .lines import BadLine, Line, LineAssembler, parse_line
from .models import End, ModelError
from .prompt import quoted
from .rules import has_negation, needs_finished_speech
from .runtime import Publish
from .seeing import Frame
from .shorten import shorter
from .state import State, Turn
from .tasks import Step, describe, same_step

log = logging.getLogger("maximus.session")

DECIDE = "The person has finished speaking. Go on, or answer ask or done."


class Worker(State):
    """State and work of one session. :class:`~maximus_server.session.LiveSession` adds the inputs."""

    def _change(self, title: str, *, kind: str = "changed") -> None:
        """A real change: the device drops what is waiting, and the model starts again from here."""
        task = self.task
        if task is None:
            return
        self.task = replace(task, rev=task.rev + 1, title=short_title(title), failed_checks=0, misses=0)
        self._finishing = self._was_done = None
        self._gate.queue = []
        self._gate.refused = []
        self.log.add(kind, task.id, self.task.rev, text=title)
        self._briefing.note("The request changed. Steps that had not run are dropped.")
        self._change_told = True
        self._last_end = "wait"
        self._replace_work("changed")
        if task.announced:
            self._announce()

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
        if not self._working and self.task is not None and not self._paused:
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
        finally:
            if turn == self._turns:
                self._working = False

    def _delay(self) -> float | None:
        """Seconds until the model should be asked: 0 for now, ``None`` for when something happens."""
        now = self._now()
        if self.task is None or self._paused:
            return None
        if self._gate.held_until is not None:
            return max(0.001, self._gate.held_until - now)
        if self._look_after is not None:
            return max(0.001, self._look_until - now)
        words = self._briefing.has_words(self._transcript, self.task.utterances)
        due: list[float] = []
        if words and self._ready:
            due.append(0.0)
        elif words and self._speaking and not must_finish(self._transcript.text(self._speaking)):
            due.append(self._last_words + self.options.pause - now)
        if self._go_on and self._finishing is None and not self._undecided():
            due.append(self._until_seen(now))
        if self._nudge_at is not None and self._speaking is None:
            due.append(self._nudge_at - now)
        if not due:
            return None
        delay = max(0.0, min(due), self._asks.wait_for_number(now))
        if self.frames.arrivals <= self._seen_before:
            delay = max(delay, self.task.started + self.options.first_picture - now)
        return delay

    def _repeats(self, action: m.Action, turn: Turn) -> bool:
        """Whether the model asks for a step again only because it has not seen the first one work.

        A key or a scroll may come several times in one answer. That is on purpose.
        """
        if any(same_step(action, waiting) for waiting in turn.queued):
            turn.again = (*turn.again, action)
            return True
        often = action.kind in ("key", "scroll")
        same = [s for s in self._mine() if same_step(action, s.action)]
        if any(s.status == "done" and s.id in turn.unseen and not self._shows(s) for s in same):
            self._wait_for_picture(action)
            return True
        return any(s.id in turn.unseen or (self._runs(s) and not often) for s in same)

    def _wait_for_picture(self, action: m.Action) -> None:
        """The model cannot see yet that a step is done. It is asked again later, but not for ever."""
        self._blind += 1
        self._briefing.note(f"not sent again: {describe(action)} is done, but no picture shows it yet.")
        if self._blind > self.options.max_model_errors:
            self._give_up("I cannot see whether it worked. Please have a look.", self.runtime.publish)

    async def _ask(self, turn: int, publish: Publish) -> None:
        task = self.task
        if task is None:
            return
        if self.conversation.tokens > self.options.shorten_now:
            self.conversation = self._shorter()
            self._briefing.restart(self.frames.latest)
        self._failure = None
        self._alone += 1
        reread = False
        if self._briefing.has_new_text(self._transcript, task.utterances):
            self._alone = 0
            self._doubt_done()  # what was finished before did not include these words
            reread = bool(self._gate.queue)
            for action, _ in self._gate.queue:
                self._briefing.note(f"not sent yet: {describe(action)}. Write it again if it still holds.")
        elif self._alone >= self.options.max_alone:
            self._give_up("This takes more steps than I expected. Please have a look.", publish)
            return
        if self._nudge_at is not None and self._now() >= self._nudge_at - 0.002:
            self._nudged = True
            self._briefing.note(DECIDE)
        self._nudge_at = None
        parts = self._briefing.compose(self._transcript, task.utterances, self.frames, self._trail)
        self.conversation = self.conversation.add("user", *parts)
        queued = tuple(action for action, _ in self._gate.queue)
        read = tuple(u for u in task.utterances if self._briefing.knows(u))
        current = Turn(self.frames.latest, self._go_on, [], read, queued, reread, unseen=self._unseen())
        self._turn = current
        self._ready, self._go_on = frozenset(), False
        self.counters["asked"] += 1
        lines = LineAssembler()
        try:
            stream = self._model.stream(self.conversation, max_tokens=self.options.max_tokens)
            async with aclosing(stream) as pieces:
                async for piece in pieces:
                    if turn != self._turns:
                        return
                    whole = (
                        lines.finish(complete=piece.complete) if isinstance(piece, End) else lines.feed(piece)
                    )
                    if isinstance(piece, End):
                        self._count_use(piece)
                    for line in whole:
                        self._read(line, current, publish)
                        if turn != self._turns:
                            return
                        if current.ended:
                            break
                    if current.ended:
                        break
        except ModelError as error:
            if turn == self._turns:
                await self._model_failed(str(error), publish)
            return
        self._drop(current, "too_long", lines.too_long)
        self._drop(current, "cut_off", lines.cut_off)
        self._after(current)

    def _count_use(self, end: End) -> None:
        self.counters["prompt_tokens"] += end.prompt_tokens or 0
        self.counters["cached_tokens"] += end.cached_tokens or 0
        self.counters["output_tokens"] += end.output_tokens or 0
        self.counters["thought"] += end.thought

    def _close_turn(self) -> None:
        """Keeps what the model really got across, so that the conversation stays true."""
        if self._turn is not None and self._turn.lines:
            self.conversation = self.conversation.add("assistant", "\n".join(self._turn.lines))
        self._turn = None

    def _drop(self, turn: Turn, reason: str, count: int = 1) -> None:
        if count:
            turn.dropped += count
            self.counters["dropped"] += count
            self.counters[f"dropped_{reason}"] += count

    def _after(self, turn: Turn) -> None:
        """Decides what an answer leads to once it is complete."""
        self._close_turn()
        self._change_told = False
        nothing = turn.ended is None and not (
            turn.inputs or turn.shown or turn.blocked or turn.dropped or turn.ignored or turn.late
        )
        if not turn.ignored:
            if self.task and not self._briefing.has_new_text(self._transcript, self.task.utterances):
                self._was_done = None  # the newer words were for us
                self._asks.accept(turn.read)
                self._answer_asks()
            if turn.reread:
                self._keep_named(turn)
        self._last_end = "wait" if nothing else turn.ended
        if turn.dropped:
            self._briefing.note(f"{turn.dropped} line(s) were not in the format and were dropped.")
        if turn.inputs or turn.shown or turn.ended not in (None, "wait"):
            self._errors = 0
        if turn.ended == "wait" or nothing:
            self._must_decide()
        elif turn.ended is None:
            self._after_open_end(turn)
        self._release()
        if self._gate.queue and self._speaking is None and self._speech.cut and not self._speech.was_asked():
            self._ask_to_repeat()
        self._settle()
        self._maybe_tidy()

    def _ask_to_repeat(self) -> None:
        """Asks for the missing part of a sentence. :class:`~maximus_server.session.LiveSession` does it."""
        raise NotImplementedError

    def _keep_named(self, turn: Turn) -> None:
        """Drops the waiting steps that the model did not name again after it had read newer words."""
        dropped = [
            action
            for action, _ in self._gate.queue
            if any(action is old for old in turn.queued) and not any(same_step(action, a) for a in turn.again)
        ]
        self._gate.queue = [q for q in self._gate.queue if not any(q[0] is action for action in dropped)]
        for action in dropped:
            self._briefing.note(f"not sent, because more was said: {describe(action)}.")
        if dropped and self._finishing is not None:
            self._finishing = None  # it counted on them
            self._go_on = True

    def _must_decide(self) -> None:
        """The model waits. Once the person has finished, that must not go on for ever."""
        if self.task is None or self._speaking is not None or self._undecided() or self._gate.queue:
            return
        if self._mine() or self._nudged:
            self._briefing.note(DECIDE)
            self._try_again()
        else:
            # More may follow: "make this a ..." and then, after a breath, "bar chart".
            self._nudge_at = max(self._now(), self._last_words + self.options.patience)

    def _after_open_end(self, turn: Turn) -> None:
        """The answer had no closing line, such as ``done``."""
        if turn.inputs:
            return  # the results come next
        if turn.shown:
            self._finishing = self._finishing or m.Reply("")
        elif turn.blocked or turn.dropped:
            self._try_again()
        elif turn.ignored and turn.had_steps_to_go:
            self._go_on = True
        elif turn.ignored and self._finishing is None and self.task and self.task.state != "asking":
            self._must_decide()

    def _try_again(self) -> None:
        """Asks once more after an answer that led nowhere, but not for ever."""
        self._errors += 1
        if self._errors < self.options.max_model_errors:
            self._go_on = True
        else:
            unclear = "I did not understand that. Please say it another way."
            self._give_up(
                "I could not work out the next step." if self._mine() else unclear, self.runtime.publish
            )

    async def _model_failed(self, why: str, publish: Publish) -> None:
        self._close_turn()
        self._errors += 1
        self.counters["model_errors"] += 1
        log.warning("%s", why)
        if self._errors >= self.options.max_model_errors:
            self._fail("I cannot reach the model right now.", publish)
            return
        self._go_on = True
        await asyncio.sleep(0.2 * 2**self._errors)

    # ---- what the model answers --------------------------------------------------------------

    def _read(self, raw: str, turn: Turn, publish: Publish) -> None:
        try:
            line = parse_line(raw)
        except BadLine as bad:
            self._drop(turn, bad.reason)
            return
        turn.lines.append(raw)
        self.counters["lines"] += 1
        if line.action is not None:
            self._asks.accept(turn.read)  # it would have said that they were not for us
            self._propose(line.action, turn, publish)
            return
        self._say_or_end(line, turn, publish)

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
        if line.verb == "say":
            turn.shown += 1
            self._say(m.Reply(text), publish)
        elif line.verb == "title" or (
            # The change is already known, or there is nothing yet that it could change.
            line.verb == "change" and (self._change_told or not self.task.announced)
        ):
            self.task = replace(self.task, title=short_title(text), named=True)
            if self.task.announced:
                self._announce(publish)
        else:
            turn.ended = line.verb
            self._end_turn(line.verb, text, publish)

    def _end_turn(self, verb: str, text: str, publish: Publish) -> None:
        if self.task is None:
            return
        if verb == "wait":
            if not self.task.announced and self._speaking is not None:
                self._announce(publish, state="listening")
        elif verb == "ask":
            self._announce(publish, state="asking")
            self._say(m.Reply(text), publish)
        elif verb == "done":
            # Words that came while the model was writing are not done yet. It reads them next.
            if not self._briefing.has_new_text(self._transcript, self.task.utterances):
                self._finishing = m.Reply(text)
            else:
                self._was_done = m.Reply(text)  # unless they turn out to be for someone else
        elif verb == "fail":
            self._give_up(text, publish)
        elif verb == "change":
            self.counters["model_changes"] += 1
            self._change(text, kind="restated")
            self._go_on = True
            self._poke()

    def _ignore(self) -> bool:
        """The newest words were for someone else. Not so if they were typed."""
        task = self.task
        if task is None:
            return True
        told = [u for u in task.utterances if self._briefing.knows(u)]
        last = self._transcript.get(told[-1]) if told else None
        if last is None or last.typed:
            return False
        self._transcript.mark_aside(last.id)
        self.counters["ignored"] += 1
        self._leave_out(last.id)
        return True

    def _leave_out(self, utterance: str) -> None:
        """Takes words that were not for us out of the request, and ends it if nothing is left."""
        if self._speaking == utterance:
            self._speaking = None
        self._asks.leave_out(utterance)
        if self.task is not None:
            if utterance in self.task.utterances and self._last_end == "wait":
                self._go_on = True  # the model may have waited only for the rest of these words
            rest = tuple(u for u in self.task.utterances if u != utterance)
            self.task = replace(self.task, utterances=rest)
            if not rest:
                self._dismiss()
                self._end_task("left_out")
            else:
                self._finishing, self._was_done = self._finishing or self._was_done, None
        self._answer_asks()
        self._release()
        self._settle()
        self._maybe_check()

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
        objection = self._gate.objection(action, turn.frame, self._request())
        frame = turn.frame or NO_PICTURE
        if objection is not None:
            self._block(action, *objection)
        elif self._overtaken(action):
            turn.late += 1
            self.counters["late"] += 1
            self._briefing.note(f"not sent, because more was said: {describe(action)}.")
        elif self._repeats(action, turn):
            self.counters["blocked_repeat"] += 1
            self._go_on = not turn.queued  # once the first one can be seen
        elif self._gate.must_wait(action, speaking=self._unfinished):
            self._gate.queue.append((action, frame))
        else:
            self._send(action, frame, publish)

    def _overtaken(self, action: m.Action) -> bool:
        """Whether the person said something, since the model was asked, that this step must not ignore.

        More words alone are no reason: a step may start while the person goes on speaking.
        """
        if self.task is None:
            return False
        unread = self._briefing.unread(self._transcript, self.task.utterances)
        risky = self._speaking is None and needs_finished_speech(action)
        return bool(unread) and (risky or has_negation(unread))

    def _drop_queue(self) -> None:
        for action, _ in self._gate.queue:
            self._briefing.note(f"not sent, because more was said: {describe(action)}.")
        self._gate.queue = []

    def _block(self, action: m.Action, reason: str, why: str) -> None:
        self.counters["blocked"] += 1
        self.counters[f"blocked_{reason}"] += 1
        self._briefing.note(f"not done: {describe(action)}: {why}.")

    def _release(self) -> None:
        """Sends steps that waited for the end of a sentence or of a "no...", if they still hold."""
        now = self._now()
        if self._gate.held_until is not None and now >= self._gate.held_until - 0.002:
            self._gate.held_until = None
        if self._look_after is not None and now >= self._look_until - 0.002:
            self._stop_looking()
        if self._gate.held_until is not None or not self._gate.queue or self.task is None:
            return
        if self._turn is not None and self._turn.reread:
            return  # the model is reading newer words, and may drop them
        if self._briefing.has_new_text(self._transcript, self.task.utterances):
            if self._speaking is None:
                self._drop_queue()
            return
        while (waiting := self._gate.take(speaking=self._unfinished)) is not None:
            action, frame = waiting
            objection = self._gate.objection(action, frame, self._request())
            if objection is not None:
                self._block(action, *objection)
            else:
                self._send(action, frame, self.runtime.publish)

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        if self.task is None:
            return
        if not self.task.announced or self.task.state != "working":
            self._announce(publish, state="working")
        name = self._ids.action()
        step = Step(name, m.Ids.short(name), self.task.id, self.task.rev, action, frame.number)
        if action.ids is not None:
            known = {s.short: s.id for s in self.steps.values()}
            action = replace(action, ids=tuple(known.get(i, i) for i in action.ids))
        ask = self._asks.current
        message = m.action_message(
            self.epoch, self.task.id, self.task.rev, name, frame.number, frame.display, action,
            from_partial=self._unfinished, ask=ask,
        )  # fmt: skip
        self._asks.sent(ask)
        self.steps = {**self.steps, name: step}
        self.counters["actions"] += 1
        self.log.add("step", self.task.id, self.task.rev, step=step.short, what=describe(action))
        if not action.draws:
            self._was_done = None
            self._briefing.note(f"{step.short} is {describe(action)}")
        publish(m.ACTION, message)
        self._pin()

    # ---- results and checks ------------------------------------------------------------------

    def _look_again(self) -> None:
        self._look_after = self.frames.arrivals
        self._look_until = self._now() + self.options.look

    def _stop_looking(self) -> None:
        """No newer picture came. Steps that may have run stay blocked until one does."""
        self._look_after = None
        for step in self._mine():
            if step.status == "unknown" and step.verdict is None and not self._shows(step):
                self.steps = {**self.steps, step.id: replace(step, overdue=True)}
                self._briefing.note(f"no newer picture shows whether {step.short} ran. Do not repeat it")
        self._go_on = self.task is not None
        self._maybe_check()

    def _note_result(self, step: Step) -> None:
        note = f"{step.short} {step.status}"
        if step.status == "unknown":
            self._gate.doubtful = {**self._gate.doubtful, step.id: step.action}
            self._look_again()
            note += ": it may have run. Do not repeat it before you have looked"
        elif step.status in ("denied", "refused"):
            self._gate.refused = [*self._gate.refused, step.action]
            who = "the person said no" if step.status == "denied" else "it is not allowed here"
            note += f": {who}. Do not try it again"
        elif step.status == "stale":
            note += ": the screen had changed. Look at the newest picture"
        if step.status != "done":
            self._finishing = self._was_done = None
        self._briefing.note(note)

    def _next_check(self) -> tuple[list[Step], bool, float] | None:
        """The steps to check, whether to check the whole request, and how long to wait first."""
        if self.task is None or self._paused:
            return None
        mine = [s for s in self._mine() if not s.action.draws and s.verdict is None]
        doubtful = self._doubtful()
        if doubtful:
            return (doubtful, False, 0.0) if all(self._shows(s) for s in doubtful) else None
        if any(self._runs(s) for s in mine):
            goal = False
        else:
            goal = self._finishing is not None and self._speaking is None and not self._gate.queue
        done = [s for s in mine if s.status == "done"]
        if not goal and not (done and self.options.check_each_step):
            return None
        now = self._now()
        wait = max((s.ended + self.options.proof - now for s in self._not_shown()), default=0.0)
        return done, goal, max(0.0, wait if goal else self._until_seen(now))

    def _maybe_check(self) -> None:
        if not self._checking and self._next_check() is not None:
            self._checking = True
            self.runtime.start_check(self._turns)

    async def check(self, turn: int, publish: Publish) -> None:
        """Compares before and after for every step that has ended, and for the whole request."""
        try:
            while turn == self._turns and (todo := self._next_check()) is not None:
                if todo[2] > 0:
                    await asyncio.sleep(min(todo[2], 0.05))
                    continue
                await self._check_now(turn, todo[0], todo[1], publish)
        finally:
            if turn == self._turns:
                self._checking = False

    async def _check_now(self, turn: int, steps: list[Step], goal: bool, publish: Publish) -> None:
        task, after = self.task, self.frames.latest
        if task is None:
            return
        inputs = [s for s in self._mine() if not s.action.draws]
        first = inputs[0].frame if goal and inputs else (steps[0].frame if steps else 0)
        before = self.frames.get(first)
        verdicts = {s.short: UNSURE for s in steps} | ({GOAL: UNSURE} if goal else {})
        finishing = self._finishing
        what = {s.short: describe(s.action) for s in steps if s.status == "unknown" or self._shows(s)}
        # A picture from before the last step cannot prove that the request is finished.
        proof = goal and not self._not_shown()
        if before is not None and after is not None and (what or proof):
            try:
                verdicts |= await self._checker.check(before, after, what, self._request() if proof else None)
            except ModelError as error:
                self.counters["check_errors"] += 1
                log.warning("check: %s", error)
        self.counters["checks"] += 1
        if turn != self._turns or self.task is None or self.task.id != task.id:
            return
        for step in steps:
            self._judge_step(step, verdicts[step.short])
        if goal and finishing is self._finishing and finishing is not None:
            self._judge_goal(verdicts[GOAL], finishing, publish)
        self._pin()
        self._poke()

    def _judge_step(self, step: Step, verdict: Verdict) -> None:
        now = self.steps.get(step.id)
        if now is None or now.status != step.status:
            return
        self.steps = {**self.steps, step.id: replace(now, verdict=verdict.answer)}
        self.log.add("checked", step.task, step.rev, step=step.short, answer=verdict.answer)
        because = f": {quoted(verdict.reason)}" if verdict.reason else ""
        if step.status == "unknown":
            if verdict.answer == "unsure":
                self._briefing.note(f"check: cannot tell whether {step.short} ran. Do not repeat it")
            else:
                self._gate.doubtful = {k: v for k, v in self._gate.doubtful.items() if k != step.id}
                ran = "ran" if verdict.answer == "yes" else "did not run"
                self._briefing.note(f"check: {step.short} {ran}{because}")
            self._go_on = True
        elif verdict.answer == "no":
            self._finishing = self._was_done = None
            self._go_on = True
            self._briefing.note(f"check: {step.short} did not work{because}")
            self._count_miss()
        elif verdict.answer == "yes" and self.task is not None:
            self.task = replace(self.task, misses=0)

    def _count_miss(self) -> None:
        if self.task is None:
            return
        self.task = replace(self.task, misses=self.task.misses + 1)
        if self.task.misses >= self.options.max_setbacks:
            self._give_up("It did not work. Please have a look.", self.runtime.publish)

    def _doubt_done(self) -> None:
        """More was said. It may be for somebody else, and then the request is finished after all."""
        self._finishing, self._was_done = None, self._finishing or self._was_done

    def _judge_goal(self, verdict: Verdict, reply: m.Reply, publish: Publish) -> None:
        if self.task is None:
            return
        if verdict.answer == "yes":
            self._complete(reply, publish)
            return
        self.task = replace(self.task, failed_checks=self.task.failed_checks + 1)
        self._finishing = None
        if self.task.failed_checks >= self.options.max_failed_checks:
            self._give_up("I could not confirm that it worked. Please have a look.", publish)
            return
        because = f": {quoted(verdict.reason)}" if verdict.reason else ""
        state = "not finished" if verdict.answer == "no" else "the pictures do not show that it is finished"
        self._briefing.note(f"check: {state}{because}")
        self._go_on = True

    def _settle(self) -> None:
        """Ends the request once the person has finished and nothing is left to do or to check."""
        if self._failure is not None and self._speaking is None:
            self._give_up(self._failure, self.runtime.publish)
        if self._finishing is None or self._speaking is not None or self.task is None:
            return
        if any(not s.action.draws for s in self._mine()) or self._gate.queue:
            self._maybe_check()
        elif not self._briefing.has_new_text(self._transcript, self.task.utterances):
            self._complete(self._finishing, self.runtime.publish)

    def _complete(self, reply: m.Reply, publish: Publish) -> None:
        self._say(reply, publish)
        self._announce(publish, state="done")
        self._end_task("done")

    def _give_up(self, text: str, publish: Publish) -> None:
        """Fails, unless the person has just said something that the model has not read yet."""
        task = self.task
        if task is not None and self._briefing.has_new_text(self._transcript, task.utterances):
            self.task = replace(task, failed_checks=0, setbacks=0, misses=0)
            self._errors = 0
            self._failure = None
            return
        self._fail(text, publish)

    def _fail(self, text: str, publish: Publish) -> None:
        if self._speaking is not None:
            # What the person is still saying may change everything, and nothing is closed before its end.
            self._failure = text
            self._go_on = False
            self._last_end = "wait"
            return
        self._say(m.Reply(text), publish)
        self._announce(publish, state="failed")
        self._end_task("failed")

    def _end_task(self, how: str) -> None:
        if self.task is not None:
            self.log.add(how, self.task.id, self.task.rev)
        self._set_repeat_timer(None)  # not the other one: newer speech may still need its answer
        self.task = None
        self._gate.clear()
        self._go_on = False
        self._start_clean()
        self._seen_before = self.frames.arrivals
        self.frames.keep_for_check(set())
        self._wake.set()
        self._maybe_tidy()

    def _start_clean(self) -> None:
        """Nothing of a request that is over may count for the next one."""
        self._finishing = self._was_done = None
        self._failure = None
        self._alone = self._blind = 0
        self._change_told = self._nudged = False
        self._nudge_at = None
        self._errors = 0
        self._briefing.forget_words()

    # ---- shorter conversation ----------------------------------------------------------------

    def _maybe_tidy(self) -> None:
        if not self._tidying and self.conversation.tokens > self.options.shorten_at:
            self._tidying = True
            self.runtime.start_tidy()

    async def tidy(self) -> None:
        """In a quiet moment, prepares a shorter conversation and lets the model server read it."""
        try:
            while self._turn is not None or self._now() - self._last_words < self.options.idle:  # noqa: ASYNC110
                await asyncio.sleep(self.options.idle / 3)  # quiet is a time, not an event
            old, latest = self.conversation, self.frames.latest
            shorter = self._shorter()
            try:
                await self._model.warm(shorter)
            except ModelError as error:
                log.warning("tidy: %s", error)
                return
            if self.conversation is old and self._turn is None:
                self.conversation = shorter
                self.counters["shortened"] += 1
                self._briefing.restart(latest)
        finally:
            self._tidying = False

    def _shorter(self) -> Conversation:
        return shorter(self.log, self._request(), self.frames.latest)
