"""The end of a request: what a step's result means, the check of what was done, and how it is closed.

``done`` is never taken from the model alone. A second question about the pictures must confirm it. If nobody
can tell whether the last step worked, the person is told what was done and asked to check. If the pictures
say no, or if there was no step, the request ends as ``failed``.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace

from . import messages as m
from .changes import has_changed, moved_by_itself
from .checker import GOAL, UNSURE, Verdict
from .models import ModelError
from .prompt import quoted
from .runtime import Publish
from .seeing import Frame
from .settling import Settler
from .tasks import Step, describe, may_have_sent, told
from .trying import FIELD_UNKNOWN, but_first, is_text_for_a_button, what_it_hit, what_was_there

log = logging.getLogger("maximus.session")

IN_PICTURE = ". Look for the way in the newest picture"
UNCHECKED = "I could not check whether it worked. Please have a look."
CHECKING = "I am checking whether that worked."
NOT_YET = "That is not finished yet, so I am going on."
UNSEEN = "I cannot see yet that it worked, so I am looking again."


def _listed(parts: list[str]) -> str:
    """``a``, ``a and b`` or ``a, b and c``."""
    *most, last = parts
    return f"{', '.join(most)} and {last}" if most else last


class Prover(Settler):
    """Checks steps and requests. A step that facts settle is not asked about, see ``settling.py``.

    :class:`~maximus_server.work.Worker` adds the questions to the model.
    """

    def _poke(self) -> None:
        """Wakes the work, or starts it."""
        raise NotImplementedError

    def _maybe_tidy(self) -> None:
        """Prepares a shorter conversation, if this one has become long."""
        raise NotImplementedError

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

    def _note_result(self, step: Step, reason: str | None = None) -> None:
        note = f"{step.short} {step.status}"
        if step.status == "unknown":
            self._gate.doubt(step.id, step.action)
            self._look_again()
            note += ": it may have run. Do not repeat it before you have looked"
        elif step.status in ("denied", "refused"):
            self._gate.refuse(step.action, during=self._open, by_person=step.status == "denied")
            who = "the person said no" if step.status == "denied" else "it is not allowed here"
            note += f": {who}. Do not try it again"
        elif step.put_off and reason == FIELD_UNKNOWN:
            note += (
                ": nothing was done, because nobody knows yet whether the text before it is in the right "
                "field. Look in the picture where that text is, and then decide again"
            )
        elif step.status == "failed" and reason == "app_not_found":
            note += (
                ": the application was not found under that name. Use its full installed name, "
                "or find it in the application launcher. Do not repeat the same app name"
            )
        elif step.status == "stale" and reason == "target_not_found" and step.action.kind == "type":
            note += (
                ": nothing was typed because no focused control could be read. Click the intended "
                "text field, wait for focus and a fresh picture, then type. Do not repeat typing "
                "without establishing focus"
            )
        elif step.status == "stale":
            missed = reason is None or reason.startswith("target_")
            why = "that control was not at that place" if missed else "the screen had changed"
            if missed and is_text_for_a_button(step):
                why = "what has the keyboard takes no text"
            there = what_was_there(step) if missed else ""
            note += f": nothing was done, because {why}{there or IN_PICTURE}"
        elif step.status == "done":
            note += what_it_hit(step)
        if step.status != "done":
            self._finishing = self._was_done = None
        self._briefing.note(note)

    def _next_check(self) -> tuple[list[Step], bool, float] | None:
        """The steps to check, whether to check the whole request, and how long to wait first."""
        waits = self._rests or self._check_must_wait() or self._sees_nothing_new()
        if self.task is None or waits:
            return None
        mine = [s for s in self._mine() if not s.action.draws and s.verdict is None]
        doubtful = self._doubtful()
        if doubtful:
            return (doubtful, False, 0.0) if all(self._shows(s) for s in doubtful) else None
        if any(self._runs(s) for s in mine):
            goal = False
        else:
            goal = self._finishing is not None and not self._speaking and not self._gate.queue
            goal = goal and not self._way_out.closed
            goal = goal and not self._briefing.has_new_text(self._transcript, self.task.utterances)
        done = [s for s in mine if s.status == "done"]
        if not goal and not self.options.check_each_step:
            done = [s for s in done if s.id in self._wanted_again]
        if not goal and not done:
            return None
        now = self._now()
        wait = max((s.ended + self.options.proof - now for s in self._not_shown()), default=0.0)
        soon = max(self._until_seen(now), 0.0 if goal else self._until_worth_a_look(done, now))
        soon = max(soon, self._until_listed(done), self._until_it_moves(done))
        return done, goal, max(0.0, wait if goal else soon, self._until_newer())

    def _until_worth_a_look(self, steps: list[Step], now: float) -> float:
        """Seconds until another check could say more than the last one. A film always brings pictures."""
        names, looked = self._looked_at
        latest = self.frames.latest
        if looked is None or latest is None or not {s.id for s in steps} <= names:
            return 0.0
        sent = min(s.frame or 0 for s in steps)
        only_a_film = moved_by_itself(looked, latest, 1, since=sent)
        if not only_a_film or any(has_changed(looked, latest, s.action) for s in steps):
            return 0.0
        return max((s.ended + self.options.proof - now for s in steps if self._has_time(s)), default=0.0)

    def _check_must_wait(self) -> bool:
        """Whether the model server has something more important to do."""
        return False

    def _put_check_off(self) -> None:
        """Ends a check that is under way. It is made again later."""
        if self._looking is not None:
            self._looking.cancel()

    def _maybe_check(self) -> None:
        if self._settle_from_facts():
            self._pin()
            self._poke()
        if not self._checking and self._next_check() is not None:
            self._checking = True
            self._watch_check()
            self.runtime.start_check(self._turns)

    def _watch_check(self) -> None:
        """A check that does not even start, or that gets stuck, must not keep the request open."""
        if self._check_timer is not None:
            self._check_timer.cancel()
        delay = self.options.check + self.options.check_late
        loop = asyncio.get_running_loop()
        self._check_timer = loop.call_later(delay, self._check_stuck, self._turns)

    def _check_stuck(self, turn: int) -> None:
        self._check_timer = None
        if turn != self._turns or not self._checking:
            return
        self._checking = False
        self._no_answer(self.runtime.publish)
        self._maybe_check()

    def _no_answer(self, publish: Publish) -> None:
        """The checker did not answer in time. The second time in a row, nobody can say that it is done."""
        self.counters["check_timeouts"] += 1
        self._silent_checks += 1
        if self._silent_checks >= self.options.max_silent_checks and self._finishing is not None:
            self._give_up(UNCHECKED, publish, rule="no_check")

    async def check(self, turn: int, publish: Publish) -> None:
        """Compares before and after for every step that has ended, and for the whole request.

        If this breaks off, by a fault of ours or because somebody cancels it, it counts as under way until
        :meth:`_check_stuck` tries again.
        """
        while turn == self._turns and (todo := self._next_check()) is not None:
            self._watch_check()
            if todo[2] > 0:
                await asyncio.sleep(min(todo[2], 0.05))
                continue
            if self._settle_from_facts({step.id for step in todo[0]}):
                self._pin()
                self._poke()
                continue
            await self._check_now(turn, todo[0], todo[1], publish)
        if turn == self._turns:
            self._checking = False

    async def _verdicts(self, steps: list[Step], goal: bool) -> dict[str, Verdict] | None:
        """What the checker says about these steps and the whole request. ``None`` if it said nothing.

        Raises :class:`ModelError` if it could not be asked.
        """
        after = self.frames.latest
        plan = self.task.plan if self.task is not None and self._checkpoint else None
        goal_request = plan.current if plan is not None and plan.current is not None else self._request()
        mine = [s for s in self._mine() if not s.action.draws]
        ran = self._that_ran(mine)
        first = ran[0].frame if goal and ran else (steps[0].frame if steps else 0)
        before = self.frames.get(first)
        what = {s.short: describe(s.action) for s in steps if s.status == "unknown" or self._shows(s)}
        # A picture from before the last step cannot prove that the request is finished.
        proof = goal and not self._not_shown()
        if after is None or not (what or proof):
            return {}
        try:
            async with asyncio.timeout(self.options.check):
                if not ran:  # nothing was done on the computer, so only this picture and the answer can tell
                    began = self.task.frame if self.task is not None else None
                    start = self.frames.get(began) if began is not None else None
                    return await self._checker.look(
                        start or after,
                        after,
                        goal_request,
                        self._told_person(),
                        wishes=self._wishes,
                        seconds=self.options.check,
                    )
                if before is None:
                    return {}
                goal_text = goal_request if proof else None
                left = [self.frames.get(n) for n in self._left_apps]
                return await self._checker.check(
                    before,
                    after,
                    what,
                    goal_text,
                    on_the_way=tuple(f for f in left if f and f not in (before, after)),
                    wishes=self._wishes,
                    seconds=self.options.check,
                )
        except TimeoutError:
            return None
        except ModelError as error:
            self.counters["check_errors"] += 1
            log.warning("check: %s", error)
            raise
        except Exception as error:
            self.counters["check_errors"] += 1
            log.error("check: %s", type(error).__name__)  # its text could hold what is on the screen
            return None

    async def _check_now(self, turn: int, steps: list[Step], goal: bool, publish: Publish) -> None:
        task, finishing = self.task, self._finishing
        if task is None:
            return
        # Then the whole request is not checked. A picture may come meanwhile.
        waited = bool(self._not_shown())
        saw = self.frames.seen
        latest, self._checks_goal = self.frames.latest, goal
        self._looked_at = frozenset(s.id for s in steps), latest
        if goal and finishing is not None and not waited:
            self._tell_early(finishing, publish)
        looking = self._looking = asyncio.ensure_future(self._verdicts(steps, goal))
        failed: ModelError | None = None
        found: dict[str, Verdict] | None = None
        try:
            found = await looking
        except ModelError as error:
            failed = error
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if not looking.cancelled() or (current is not None and current.cancelling()):
                raise
            self.counters["checks_put_off"] += 1
            return
        finally:
            self._looking = None
        self.counters["checks"] += 1
        self._checks_alone += 1
        if turn != self._turns or self.task is None or self.task.id != task.id:
            return
        self._tally = replace(self._tally, questions=self._tally.questions + 1)
        for step in steps:
            self._judge_by_model(step, (found or {}).get(step.short, UNSURE), saw, latest)
        if failed is not None:
            await self._not_checked(failed, publish)
            return
        if found is None:
            self._no_answer(publish)
        else:
            self._silent_checks = 0
        if goal and finishing is self._finishing and finishing is not None:
            unseen = self._not_shown()
            if unseen and all(s.status == "done" for s in unseen):
                self._end_unseen(unseen, publish)
            elif unseen or not waited:
                self._judge_goal((found or {}).get(GOAL, UNSURE), finishing, publish, saw)
        self._pin()
        self._poke()

    def _tell_early(self, reply: m.Reply, publish: Publish) -> None:
        """Says what was done while that is still checked. The reply of the model is a claim, and comes later.

        Only if all that is known speaks for it: every step ran, the screen changed after them, and no check
        has said no. That something was sent is never said before the check.
        """
        if self._checkpoint:
            return
        mine = [s for s in self._mine() if not s.action.draws]
        ran = bool(mine) and all(s.status == "done" and s.verdict in (None, "yes") for s in mine)
        sent = any(may_have_sent(s.action, [t.action for t in mine if t.sent > s.sent]) for s in mine)
        fits = ran and not sent and self.task is not None and not self.task.failed_checks
        if fits and reply.shown and not self._told_early:
            self._told_early = True
            did = _listed([told(s.action) for s in mine[-3:]])
            self._say(m.Reply(f"I {did}. {CHECKING}"), publish)

    def _tell_not_yet(self, answer: str, publish: Publish) -> None:
        """Takes back what was said early. The work goes on."""
        if self._told_early:
            self._say(m.Reply(NOT_YET if answer == "no" else UNSEEN), publish)

    async def _not_checked(self, error: ModelError, publish: Publish) -> None:
        """Says nothing about the work, so the model must not hear that it failed: it would do it again."""
        self._pin()
        self._poke()
        if not error.again:
            self._fail(error.tell or UNCHECKED, publish, rule="no_check")
            return
        self._no_answer(publish)
        if self._finishing is not None:
            self._watch_check()
            # Each new picture is a reason to look again. So it rests, even if the service names no time.
            rest = max(error.after, 0.2 * 2**self._silent_checks)
            await asyncio.sleep(min(rest, self.options.check))

    def _told_person(self) -> tuple[str, ...]:
        """What was said and drawn for this request. For a question, that is all that was asked for."""
        drawn = [
            f"{describe(s.action)} {quoted(s.action.text)}"
            for s in self._mine()
            if s.action.draws and s.action.text
        ]
        last = self._finishing.shown if self._finishing is not None else ""
        return (*self._said, *drawn, *((last,) if last else ()))

    def _judge_by_model(self, step: Step, verdict: Verdict, saw: int, picture: Frame | None) -> None:
        """Takes what the model says of a step, unless facts have settled it meanwhile."""
        now = self.steps.get(step.id)
        if now is None or now.verdict != step.verdict:
            return
        self._judge_step(step, verdict, saw)
        now = self.steps.get(step.id)
        if now is None or now.verdict is None:
            return  # it still has time, and is looked at again
        self._count_verdict(now.verdict)
        if now.verdict == "yes" and picture is not None:
            self._note_proof(step, picture.number)

    def _judge_step(self, step: Step, verdict: Verdict, saw: int, *, by_facts: bool = False) -> None:
        now = self.steps.get(step.id)
        if now is None or now.status != step.status:
            return
        if verdict.answer != "yes" and self._has_time(now):
            self._wait_for_newer(saw)
            return
        if verdict.answer == "no" and now.status == "done" and self._is_overlaid(now):
            verdict = replace(verdict, answer="unsure")
        self.steps = {**self.steps, step.id: replace(now, verdict=verdict.answer, proved=saw)}
        if step.id in self._held_uncertain:
            self._rest_until, self._go_on = 0.0, True  # one more of it waited for just this answer
        self.log.add("checked", step.task, step.rev, step=step.short, answer=verdict.answer)
        self._log_check(now, f"{verdict.answer} from facts" if by_facts else verdict.answer)
        because = f": {quoted(verdict.reason)}" if verdict.reason else ""
        if step.status == "unknown":
            if verdict.answer == "unsure":
                self._briefing.note(f"check: cannot tell whether {step.short} ran. Do not repeat it")
            elif verdict.answer == "no" and self._may_be_out(step):
                self._briefing.note(
                    f"check: {step.short} does not show{because}. It may be out all the same, so do not send "
                    "it again. Ask the person"
                )
            else:
                self._gate.doubtful = {k: v for k, v in self._gate.doubtful.items() if k != step.id}
                ran = "ran" if verdict.answer == "yes" else "did not run"
                self._briefing.note(f"check: {step.short} {ran}{because}")
            self._go_on = True
        elif verdict.answer == "no":
            self._finishing = self._was_done = None
            self._go_on = True
            self._briefing.note(f"check: {step.short} did not work{because}")
            self._tell_not_yet("no", self.runtime.publish)
            self._count_miss(now)
        elif verdict.answer == "yes" and self.task is not None:
            if step.id in self._wanted_again and not self._errors:
                self._rest_until, self._awaited = 0.0, None  # the same step may go out again at once
            self.task = replace(self.task, misses=0)

    def _may_be_out(self, step: Step) -> bool:
        """Whether a step may have sent something. A picture without it is then no proof that it did not.

        The core knows the real control. Without its word, the name has to do.
        """
        if step.serious is not None:
            return step.serious
        earlier = [s.action for s in self._mine() if s.sent < step.sent and not s.action.draws][-1:]
        typed = [a for a in earlier if a.kind == "type"]
        return may_have_sent(step.action, ()) or any(may_have_sent(a, [step.action]) for a in typed)

    def _is_overlaid(self, step: Step) -> bool:
        """Whether a later step had an effect. :class:`~maximus_server.holding.Holder` knows."""
        raise NotImplementedError

    def _count_miss(self, step: Step) -> None:
        """What follows if a step changed nothing. :class:`~maximus_server.stuck.Stuck` does it."""
        raise NotImplementedError

    def _log_check(self, step: Step, answer: str) -> None:
        """A line in the log. :class:`~maximus_server.stuck.Stuck` writes it."""
        raise NotImplementedError

    def _doubt_done(self) -> None:
        """More was said. It may be for somebody else, and then the request is finished after all."""
        self._finishing, self._was_done = None, self._finishing or self._was_done

    def _judge_goal(self, verdict: Verdict, reply: m.Reply, publish: Publish, saw: int) -> None:
        if self.task is None or self._way_out.closed:
            return  # the end of a sentence went missing meanwhile. What the person says next is checked again
        if verdict.answer == "yes":
            plan = self.task.plan
            if self._checkpoint and plan is not None and plan.current is not None:
                self.log.add("objective_verified", self.task.id, self.task.rev, objective=plan.current)
                advanced = plan.advance(self.frames.latest.number if self.frames.latest else None)
                self.task = replace(self.task, plan=advanced, failed_checks=0)
                self._checkpoint = False
                self._finishing = self._was_done = None
                self._go_on = True
                self._briefing.note(advanced.summary())
                return
            self._complete(reply, publish)
            return
        if self._may_still_show():
            self._wait_for_newer(saw)
            return
        self.task = replace(self.task, failed_checks=self.task.failed_checks + 1)
        self._finishing = None
        if self.task.failed_checks >= self.options.max_failed_checks:
            text = but_first(self._mine(), "could not confirm that it worked. Please have a look.")
            self._give_up(text, publish, rule="checks")
            return
        because = f": {quoted(verdict.reason)}" if verdict.reason else ""
        self._tell_not_yet(verdict.answer, publish)
        state = "not finished" if verdict.answer == "no" else "the pictures do not show that it is finished"
        self._briefing.note(f"check: {state}{because}")
        self._go_on = True

    def _end_unseen(self, steps: list[Step], publish: Publish) -> None:
        """The last steps ran, and no picture shows whether they worked.

        Asking the model again would not help: it sees the same picture.
        """
        if self._way_out.closed:
            return
        self.counters["ended_unseen"] += 1
        did = " and ".join(told(s.action) for s in steps[-3:])
        if all(map(self._shows_effect, steps)):
            seen = "I cannot tell whether that worked"
        elif all(map(self._shows, steps)):
            seen = "The screen shows no change"
        else:
            seen = "I could not see whether that worked"
        self._complete(m.Reply(f"I {did}. {seen}, so please check."), publish)

    def _settle(self) -> None:
        """Has the request checked once the person has finished and nothing is left to do."""
        if self._failure is not None and not self._speaking:
            text, about_step, rule = self._failure
            self._give_up(text, self.runtime.publish, about_step=about_step, rule=rule)
        if self._finishing is not None and not self._speaking and self.task is not None:
            self._maybe_check()

    def _complete(self, reply: m.Reply, publish: Publish) -> None:
        # Without a reply, what was said during the check would stay on the screen.
        silent = self._told_early and not reply.shown
        late = "" if reply.shown else self._came_too_late()
        self._say(m.Reply(late or "Done.") if late or silent else reply, publish, last=True)
        self._announce(publish, state="done")
        self._end_task("done")

    def _came_too_late(self) -> str:
        """What the device had done all the same, though it was taken back. Its result says so."""
        ran = [s for s in self._mine() if s.id in self._recalled and s.status == "done"]
        return f"I had already {told(ran[-1].action)}." if ran else ""

    def _give_up(self, text: str, publish: Publish, *, about_step: bool = True, rule: str = "other") -> None:
        """Fails, unless the person has just said something that the model has not read yet.

        A step that has just run gets its time first. If nobody can tell whether it worked, the person hears
        that, and no ``failed``: they would do it again. ``about_step`` is false if the reason is another one.
        ``rule`` is a word for the log.
        """
        task = self.task
        if task is not None and self._briefing.has_new_text(self._transcript, task.utterances):
            self.task = replace(task, failed_checks=0, setbacks=0, misses=0, turned_down=0)
            self._errors = 0
            self._failure = None
            return
        if about_step and self._may_still_show():
            self._ask_with_newer()
            return
        last = self._last_ended()
        if about_step and last is not None and self._may_have_worked(last) and not self._speaking:
            self._end_unseen([last], publish)
            return
        self._fail(text, publish, about_step=about_step, rule=rule)

    def _ask_with_newer(self) -> None:
        """Asks the model again once there is more to see, or the last step has had its time."""
        self._wait_for_newer(self._asked_with)
        self._failure = None
        self._go_on = True

    def _may_have_worked(self, step: Step) -> bool:
        """Whether a step ran and nobody can say what came of it. Doing a scroll again would hurt nobody."""
        unclear = step.verdict in (None, "unsure") and step.action.kind != "scroll"
        return step.status == "done" and unclear and not self._way_out.closed

    def _fail(self, text: str, publish: Publish, *, about_step: bool = False, rule: str = "other") -> None:
        if self._speaking:
            # What the person is still saying may change everything, and nothing is closed before its end.
            self._failure = (text, about_step, rule)
            self._go_on = False
            self._last_end = "wait"
            return
        self._say(m.Reply(text), publish, last=True)
        self._announce(publish, state="failed")
        self._end_task("failed")

    def _end_task(self, how: str) -> None:
        self._tell_checks(how)
        if self.task is not None:
            self.log.add(how, self.task.id, self.task.rev)
            self._keep_noes()
        self._set_repeat_timer(None)  # not the other one: newer speech may still need its answer
        self.task = None
        self._gate.end_work()
        self._go_on = False
        self._start_clean()
        self._seen_before = self.frames.arrivals
        self.frames.keep_for_check(set())
        self._wake.set()
        self._maybe_tidy()

    def _start_clean(self) -> None:
        """Nothing of a request that is over may count for the next one."""
        self._tell_checks("given up")  # nothing is left to tell if it has ended in another way
        self._finishing = self._was_done = None
        self._failure = None
        self._told_early = False
        self._wanted_again = self._said_unseen = self._too_soon = frozenset()
        self._held_uncertain = {}
        self._looked_at, self._awaited = (frozenset(), None), None
        self._saw_too_early = None
        self._left_apps = ()
        self._alone = self._checks_alone = self._blind = self._silent_checks = 0
        self._said = ()
        self._told_no = False
        self._way_out.end_work()
        self._question = ""
        self._change_told = self._nudged = False
        self._nudge_at, self._rest_until, self._waits_for_last = None, 0.0, False
        self._errors = 0
        self._briefing.forget_words()
