"""One person's live session: what they say, show and do goes in, proposed steps come out.

It knows nothing about the network. :mod:`maximus_server.app` connects it to semafore-sdk, and tests and
the model comparison connect it to a script. Every method runs on one event loop.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace

from . import messages as m
from .announcer import short_title
from .conversation import Conversation
from .hearing import Judgement, Relation
from .prompt import ACTION_PROMPT
from .runtime import Runtime
from .seeing import Frame
from .tasks import Task
from .work import Worker


class LiveSession(Worker):
    """See the module text."""

    _resumed: float = -1.0  # when the person last let us go on
    _stopped: bool = False  # until the device numbers a new request
    _silence_timer: asyncio.TimerHandle | None = None

    # ---- what the device sends ---------------------------------------------------------------

    def heard(self, update: m.WordUpdate) -> None:
        """Speech, finished or not."""
        self._take_words(update, typed=False)

    def typed(self, typed: m.Typed) -> None:
        """Text typed to Maximus. It counts as a finished sentence that is certainly for us."""
        self.counters["typed"] += 1
        name = f"typed-{self.counters['typed']}"
        if typed.ask is not None and typed.epoch >= self.epoch:
            self.adopt_epoch(typed.epoch)
            self._stopped = False
            self._asks.complete(typed.ask)
        self._take_words(m.WordUpdate(name, typed.text, True, epoch=typed.epoch), typed=True)

    def picture(self, frame: Frame) -> None:
        """A new picture of the screen."""
        display = self._displays.pop(frame.number, frame.display)
        self.frames.add(replace(frame, display=display))
        if self._look_after is not None and self.frames.arrivals > self._look_after:
            self._look_after = None
        self._maybe_check()
        self._wake.set()

    def screen_info(self, info: m.ScreenInfo) -> None:
        """Which display the next picture shows."""
        self.adopt_epoch(info.epoch)
        self.frames.set_display(info.frame, info.display)
        if info.epoch == self.epoch:
            self._displays = {**dict(list(self._displays.items())[-8:]), info.frame: info.display}

    def pointer(self, point: m.Pointer) -> None:
        """Where the person's own pointer is."""
        self.adopt_epoch(point.epoch)
        if point.epoch == self.epoch:
            self._trail.add(point)

    def result(self, result: m.Result) -> None:
        """How an action ended."""
        step = self.steps.get(result.id)
        if result.epoch < self.epoch or step is None or not (step.status == "sent" or step.assumed):
            self.counters["result_ignored"] += 1
            return
        latest = self.frames.latest
        # The device names the newest picture it had when the step ended. Only a later one shows the effect.
        seen_after = latest is not None and result.frame is not None and latest.number > result.frame
        self.steps[step.id] = step.ends(
            result.status, self.frames.arrivals, self._now(), seen_after=seen_after
        )
        self._gate.doubtful = {k: v for k, v in self._gate.doubtful.items() if k != step.id}
        self.log.add("result", step.task, step.rev, step=step.short, status=result.status)
        if self.task is None or step.task != self.task.id:
            return
        if step.action.draws and result.status == "done":
            return
        if step.rev != self.task.rev and result.status in ("cancelled", "stale"):
            return
        self._note_result(self.steps[step.id])
        self._go_on = True
        if step.rev == self.task.rev:
            self._count_setback(result.status)
        if result.status == "unknown" and self._turn is not None:
            self._replace_work("step_unknown")  # this answer was planned without knowing that
        self._maybe_check()
        self._poke()

    def _count_setback(self, status: str) -> None:
        """Stops a plan whose step did not work, and gives up when nothing works."""
        if self.task is None or status == "cancelled":
            return
        self.task = replace(self.task, setbacks=0 if status == "done" else self.task.setbacks + 1)
        if status == "done":
            return
        self._gate.queue = []
        if self.task.setbacks >= self.options.max_setbacks:
            self._give_up("It did not work. Please have a look.", self.runtime.publish)
        if self._turn is not None and self._turn.inputs:
            self._replace_work("step_failed")

    def control(self, control: m.Control) -> None:
        """Stop, takeover, resume or clear_memory."""
        if control.event == "stop":
            if control.epoch > self.epoch:
                self.stop_acting(control.epoch)
            return
        if control.epoch < self.epoch:
            self.counters["control_ignored"] += 1
            return
        self.adopt_epoch(control.epoch)
        if control.event == "asked":
            self._asked(control.ask)
        elif control.event == "takeover":
            self._paused = True
            self._gate.queue = []
            self._replace_work("takeover")
        elif control.event == "resume":
            self._paused = False
            self._resumed = self._now()
            self._look_again()
            self._briefing.note("The person used the computer themselves and gave it back. Look again.")
            self._go_on = self.task is not None
            self._maybe_check()  # a picture may have come while the person was busy
            self._poke()
        else:
            self.forget()

    def _asked(self, number: int | None) -> None:
        """A request was opened, by speech whose words are still to come, or by going on after a takeover."""
        if number is None:
            return
        self._stopped = False
        if self._now() - self._resumed <= 0.2:
            self._asks.complete(number)
        else:
            self._asks.opened(number, self._now())
        self._answer_asks()

    def adopt_epoch(self, epoch: int) -> None:
        """A higher epoch means that Stop was pressed, even if its own message is still on the way."""
        if epoch <= self.epoch:
            return
        self.stop_acting(epoch)

    def stop_acting(self, epoch: int) -> None:
        """The person pressed Stop. The device has already dropped everything; so do we."""
        self.epoch = max(self.epoch, epoch)
        self._stopped = True
        self._ended = self._reply = None
        busy = self.task is not None
        if self.task is not None:
            self.log.add("stopped", self.task.id, self.task.rev)
        self._drop_request()
        self._asks.close()
        self._stop_timers()
        self._paused = False
        if busy:
            self._briefing.note(
                "The person pressed Stop. That request is over. Its last step may be half done."
            )

    def stop_talking(self) -> None:
        """Ends spoken output only. The first version does not speak, so there is nothing to end."""
        self.counters["stop_talking"] += 1

    def forget(self) -> None:
        """Forgets the conversation, the pictures and the log, and ends the request."""
        if self.task is not None and self.task.announced:
            self.task = replace(self.task, title="")
            self._announce(state="ignored")
        self._drop_request()
        self._ended = self._reply = None
        self._paused = False
        self.log.clear()
        self.frames.clear()
        self._trail.clear()
        self._briefing.forget()
        self.conversation = Conversation().add("system", ACTION_PROMPT)

    def reconnected(self, runtime: Runtime, hello: m.Hello) -> None:
        """The device is back on a new connection. Anything not answered may or may not have run."""
        self.runtime = runtime
        self._working = self._checking = self._tidying = False
        self._turns += 1
        self._close_turn()
        if hello.epoch > self.epoch:
            self.stop_acting(hello.epoch)
            return
        for step in list(self.steps.values()):
            if step.waiting or step.id in hello.waiting:
                ended = step.ends("unknown", self.frames.arrivals, self._now(), seen_after=False)
                self.steps[step.id] = replace(ended, assumed=True)
                self._note_result(self.steps[step.id])
        self._look_again()
        self._briefing.note("The connection was lost and is back. Look at the newest picture first.")
        self._go_on = self.task is not None
        if self.task is not None and self.task.announced:
            self._announce()
        elif self.task is None:
            self._repeat_end()
        self._answer_asks()
        self._listen_until(self.options.patience)
        self._poke()

    def disconnected(self) -> None:
        """The connection is gone. Nothing runs until the device is back."""
        self._turns += 1
        self._close_turn()
        self._stop_timers()
        self._listen_until(None)
        self._working = self._checking = self._tidying = False
        self._gate.queue = []

    # ---- words -------------------------------------------------------------------------------

    def _listen_until(self, delay: float | None) -> None:
        """Speech whose end got lost, with a connection for example, must not stay open for ever."""
        if self._silence_timer is not None:
            self._silence_timer.cancel()
        name, loop = self._speaking, asyncio.get_running_loop()
        self._silence_timer = (
            None if delay is None or name is None else loop.call_later(delay, self._end_speech, name)
        )

    def _end_speech(self, name: str) -> None:
        said = self._transcript.get(name)
        if self._speaking == name and said is not None:
            self.counters["speech_lost"] += 1
            self._take_words(m.WordUpdate(name, said.text, True, said.words), typed=False)

    def _take_words(self, update: m.WordUpdate, *, typed: bool) -> None:
        if update.epoch is not None:
            if update.epoch < self.epoch:
                self.counters["words_ignored"] += 1
                return
            self.adopt_epoch(update.epoch)
        elif self._stopped:
            self.counters["words_ignored"] += 1  # the end of what was being said at Stop
            return
        before = self._transcript.get(update.utterance)
        if before is not None and before.final:
            return
        judged = self._transcript.update(update, active=self.task is not None, typed=typed)
        self._last_words = self._now()
        if judged.relation is not Relation.ASIDE:
            self._nudge_at, self._nudged = None, False
        if not typed:
            ours = judged.relation is not Relation.ASIDE
            self._asks.words(update.utterance, self._last_words, ours=ours)
        ended = update.final and self._speaking == update.utterance
        if update.final:
            self._speaking = None if ended else self._speaking
        elif judged.relation is not Relation.ASIDE:
            self._speaking = update.utterance
        if update.final:
            self._asks.finished(update.utterance)
        self._listen_until(self.options.silence)
        self._respond(judged, update)
        self._release()
        if update.final:
            self._settle()
            self._maybe_check()
            self._answer_asks()
        self._poke()

    def _respond(self, judged: Judgement, update: m.WordUpdate) -> None:
        relation = judged.relation
        self.counters[f"words_{relation.value}"] += 1
        if relation is Relation.ASIDE:
            self._leave_out(update.utterance)
            return
        if relation is Relation.HOLD:
            self._gate.held_until = self._now() + self.options.hold
            self._doubt_done()
            return
        if relation is Relation.ABANDONED:
            self._abandon()
            return
        if relation is Relation.SAME and not update.final:
            return
        self._gate.held_until = None
        self._ready = judged.ready
        if self.task is None:
            if self._transcript.get(update.utterance) is None or relation is Relation.SAME:
                return
            self._open_task(update)
            return
        if update.utterance not in self.task.utterances:
            self.task = replace(self.task, utterances=(*self.task.utterances, update.utterance)[-20:])
        if relation is Relation.CHANGED:
            self._change(update.text)
        elif relation is not Relation.SAME:
            self._doubt_done()
        elif self._last_end != "wait" and self._turn is None:
            # The model already dealt with these words. That they are now finished needs no answer.
            self._briefing.know_finished(update.utterance)

    def _open_task(self, update: m.WordUpdate) -> None:
        self.task = Task(
            self._ids.task(), short_title(update.text), self._now(), utterances=(update.utterance,)
        )
        self._finishing = None
        self._go_on = False
        self.steps = {}
        self._last_end = "wait"
        self.log.add("request", self.task.id, 1, text=update.text)
        self._replace_work("request")

    def _abandon(self) -> None:
        if self.task is None:
            return
        self.log.add("abandoned", self.task.id, self.task.rev)
        self.task = replace(self.task, rev=self.task.rev + 1, state="ignored", title="")
        if self.task.announced:
            self._announce()
        self._drop_request()
        self._briefing.note("The person gave up the earlier request.")

    def _drop_request(self) -> None:
        self._stop_timers()
        self.task = None
        self.steps = {}
        self._gate.clear()
        self._start_clean()
        self._listen_until(None)
        self._go_on = self._ready = False
        self._speaking = None
        self._transcript.close()
        self._seen_before = self.frames.arrivals
        self.frames.keep_for_check(set())
        self._replace_work("dropped")
