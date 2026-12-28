"""One person's live session: what they say, show and do goes in, proposed steps come out.

It knows nothing about the network. :mod:`maximus_server.app` connects it to semafore-sdk, and tests and
the model comparison connect it to a script. Every method runs on one event loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from . import messages as m
from .announcer import short_title
from .asking import asks_for_something
from .conversation import Conversation
from .hearing import KEEP, Judgement, Relation, Utterance, wants_nothing
from .joining import Joined, Part, alone_if_it_stops
from .listener import UNHEARD
from .once import one_message
from .refusals import named_verbs, negated_verbs
from .rules import may_limit, plain
from .runtime import Runtime
from .tasks import Task
from .waiting import Waiting

#: How soon after a new connection the device repeats the numbers that are still open.
AGAIN_S = 0.5


class LiveSession(Waiting):
    """See the module text."""

    _stopped: bool = False  # until the device numbers a new request
    _silence_timer: asyncio.TimerHandle | None = None
    #: Numbers for the device's utterances that were joined to speech that was cut off.
    _joined: Mapping[str, int] = MappingProxyType({})
    _joined_count: int = 0
    _asked_for: str | None = None  # the cut speech that the person was asked to say again
    _words_before: tuple[m.Word, ...] = ()
    _words_before_in: str | None = None  # the speech from the microphone that they belong to
    _unheard: bool = False  # the connection was lost during speech that is not in ``_open``
    _late: frozenset[str] = frozenset()  # utterances that go on although the device has closed their number

    # ---- what the device sends ---------------------------------------------------------------

    @one_message()
    def heard(self, update: m.WordUpdate) -> None:
        """Speech that the device recognised, finished or not."""
        if update.cut:  # words that go on, and then an end of which nothing was heard
            self.heard(replace(update, final=False, cut=False))
            self.heard(replace(update, text="", words=(), cut=False))
            return
        speech, name, said = self._speech, update.utterance, update.text
        warned = False
        if update.epoch is not None:
            self.adopt_epoch(update.epoch)
        old = update.epoch is not None and update.epoch < self.epoch
        if self._is_left_over(name, update.text, old=old):
            return
        if not self._stopped and update.epoch in (None, self.epoch):
            self._notice_own_silence(name)
            part = self._as_part(update) if name in self._joined else None
            blank = not plain(update.text)
            if self._only_warns(part, update):
                self.heard(replace(update, final=False))
                if warned := self.task is not None and self._way_out.held:
                    update = replace(update, text="", words=())
            elif self._is_noise(part, update):
                update = replace(update, text="", words=())
                if self._transcript.get(name) is None and not (part and speech.goes_on_in(part)):
                    self._skip_noise(name, said, final=update.final)
                    return
                if not blank:  # it may have been the start of a "stop"
                    self._way_out.sounds(name)
                    others = {other: at for other, at in self._others.items() if other != name}
                    self._others = others if update.final else {**others, name: self._now()}
            self._leave_late(self._as_part(update) if name in self._joined else None, update.text)
            self._joins_lost(name, update.text)
            self._starts_anew(name, self._as_part(update) if name in self._joined else None, update.text)
        # Unless something was cut off, a new sentence is one of its own, even if another is still being said.
        alone = name in self._open or not (speech.waits or speech.keeps_no)
        if alone and name not in self._joined:
            if update.final and not plain(update.text) and (name in self._open or name in self._others):
                self._end_speech(name)  # there were words, and their end is missing
            else:
                self._take_words(update, typed=False)
            return
        # Something was cut off. Words after that are read together with it, as from the microphone.
        cut = self._transcript.get(speech.name or "")
        part = self._as_part(update)
        joined = speech.take(part, self._now(), active=self.task is not None)
        if joined is None:
            self._keep_late_no(part)
            return
        self._goes_on(joined, name)
        if not plain(update.text):
            self._lose_end(joined.update.utterance)
            if warned or self._is_unclear(said, final=update.final):
                self._asks.accept((joined.update.utterance,))
                self._ask_about(name)
            if joined.update.utterance in self._late:  # it takes no later words along
                self._speech.close(over=True)
                self._say_too_late(joined.update.utterance)
            return
        if joined.goes_on:
            self._words_before = cut.words if cut is not None else ()
        elif joined.again is not None:
            self._words_before = ()
        whole = alone_if_it_stops(joined.update, update.text)
        words = (*self._words_before, *update.words) if whole is joined.update else update.words
        whole = replace(whole, words=words, epoch=update.epoch)
        self._take_words(whole, typed=False, new=update.text)
        self._ask_for_the_rest(joined)

    def _as_part(self, update: m.WordUpdate) -> Part:
        number = self._joined.get(update.utterance)
        if number is None:
            self._joined_count += 1
            number = self._joined_count
            self._joined = {**dict(list(self._joined.items())[-20:]), update.utterance: number}
        return Part(m.WORDS_TRACK, number, update.text, "final" if update.final else "live")

    @one_message()
    def spoken(self, part: Part) -> None:
        """Speech from the microphone. Parts of one sentence are only ever judged together."""
        if self._is_left_over(f"{part.source}-{part.number}", part.text):
            return
        update, unclear = m.WordUpdate("", part.text, part.state != "live"), False
        warned = False
        if part.state == "final" and self._only_warns(part, update):
            self.spoken(replace(part, state="live"))
            if warned := self.task is not None and self._way_out.held:
                part = replace(part, text="")
        elif part.state not in ("over", "lost") and self._is_noise(part, update):
            unclear = self._is_unclear(part.text, final=part.state == "final")
            said, part = part.text, replace(part, text="")
            if not self._speech.goes_on_in(part):
                name = f"{part.source}-{part.number}"
                self._skip_noise(name, said, final=part.state == "final")
                if part.state == "gap":
                    self._end_speech(name)  # the sound stopped, so more words may be missing
                return
        self._leave_late(part, part.text)
        self._joins_lost("", part.text)
        self._starts_anew("", part, part.text)
        cut = self._transcript.get(self._speech.name or "")
        over = cut is not None and cut.aside and not may_limit(cut.text) and not self._speech.lost
        if self._speech.cut and over and not self._speech.goes_on_in(part):
            self._speech.close()  # what follows talk with somebody else may well be for us
        self._notice_own_silence(self._speech.name if self._speech.goes_on_in(part) else None)
        joined = self._speech.take(part, self._now(), active=self.task is not None)
        if joined is not None and part.state in ("gap", "lost"):
            self._way_out.sounds(joined.update.utterance)
        if joined is None:
            self._keep_late_no(part)
            return
        self._goes_on(joined, f"{part.source}-{part.number}")
        whole = self._with_times(alone_if_it_stops(joined.update, part.text), part, cut, joined)
        self._take_words(whole, typed=False, new=None if part.state == "over" else part.text)
        if unclear or warned:
            self._asks.accept((joined.update.utterance,))
            self._ask_about(f"{part.source}-{part.number}")
        self._ask_for_the_rest(joined)

    def _with_times(
        self, whole: m.WordUpdate, part: Part, known: Utterance | None, joined: Joined
    ) -> m.WordUpdate:
        """The words with their times on the device's clock. Without any if not all of them are known."""
        if joined.goes_on or self._words_before_in != whole.utterance:
            self._words_before = known.words if joined.goes_on and known is not None else ()
            self._words_before_in = whole.utterance
        own = tuple(m.Word(word, self._device_clock.at(moment)) for word, moment in part.words)
        words = known.words if part.state == "over" and known is not None else (*self._words_before, *own)
        return replace(whole, words=words if len(words) == len(whole.text.split()) else ())

    def _leave_late(self, part: Part | None, text: str) -> None:
        """The device had closed the number of a sentence that went on, and then that was cut off.

        What is said next has a number of its own, and that must get an answer. The old words are left out.
        But a piece is missing right before the new ones, so the person is asked to say it again.
        """
        name = self._speech.name
        late = name is not None and name in self._late and self._speech.waits
        if not late or not plain(text) or (part is not None and self._speech.goes_on_in(part)):
            return
        self._late = self._late - {str(name)}
        self._speech.outlive(missing=True)

    def _joins_lost(self, name: str, text: str) -> None:
        """A sentence lost its end, and nobody was asked yet. These words may be the rest of it."""
        if plain(text) and (lost := self._leave_lost(name)) is not None:
            self._words_before = ()
            self._shut(lost)
            known = m.WordUpdate(lost, self._transcript.text(lost), False)
            self._speech.adopt(lost, self._as_part(known))

    def _ask_for_the_rest(self, joined: Joined) -> None:
        """Some of the speech is missing. What is known of it may say the opposite."""
        if self._speech.lost:
            self._asks.no_sign(joined.update.utterance)
        if self._speech.cut and self._speech.lost:
            whole = self._transcript.get(joined.update.utterance)
            if self.task is None and whole is not None and whole.aside:
                return  # talk with somebody else, and there is no work that the missing piece could stop
            self._lose_end(joined.update.utterance)  # at once. The question can wait a moment
            self._ask_after(self.options.unheard)

    @one_message()
    def typed(self, typed: m.Typed) -> None:
        """Text typed to Maximus. It counts as a finished sentence that is certainly for us."""
        self._joins_lost("", typed.text)
        if (self._speech.cut or self._speech.lost) and self._speech.name is not None:
            self._shut(self._speech.name)  # the person goes on in writing
            if self._speech.answered(self._now()):
                self._leave_cut_words()
            elif asks_for_something(typed.text, typed=True):
                self._leave_unheard(self._speech.name)
            self._speech.asked(self._now())  # what is said very soon may still be the rest of it
        self._asked_anew()
        self.counters["typed"] += 1
        name = f"typed-{self.counters['typed']}"
        if typed.ask is None:
            self._asks.without_number()
        elif typed.epoch >= self.epoch:
            self.adopt_epoch(typed.epoch)
            self._stopped = False
            self._asks.complete(typed.ask)
        self._take_words(m.WordUpdate(name, typed.text, True, epoch=typed.epoch), typed=True)

    def pointer(self, point: m.Pointer) -> None:
        """Where the person's own pointer is."""
        self._device_clock.saw(point.at, self._now())
        self.adopt_epoch(point.epoch)
        if point.epoch == self.epoch:
            self._trail.add(point)

    def control(self, control: m.Control) -> None:
        """Stop, takeover, resume, clear_memory, or local: what the device did by itself."""
        if control.event == "stop":
            if control.epoch > self.epoch:
                self.stop_acting(control.epoch)
            return
        if control.event == "clear_memory" and control.epoch < self.epoch:
            self.forget()  # it may come again after a lost connection, and a Stop may have overtaken it
            return
        if control.epoch < self.epoch:
            self.counters["control_ignored"] += 1
            return
        self.adopt_epoch(control.epoch)
        if control.event == "local":
            # It asks for nothing. The model hears of it with the next request.
            if control.local is not None:
                self._briefing.note(m.what_was_done(control.local))
        elif control.event == "asked":
            self._asked(control.ask, control.source)
        elif control.event == "takeover":
            self._paused = True
            self._drop_queue("the person used the computer")
            self._replace_work("takeover")
            self._poke()  # which only looking goes on after
        elif control.event == "resume":
            self._paused = False
            self._resumed = self._now()
            self._expect_results()
            if self._watch is None:
                self._look_again()
                self._briefing.note("The person used the computer themselves and gave it back. Look again.")
                self._go_on = self.task is not None
            self._maybe_check()  # a picture may have come while the person was busy
            self._poke()
        else:
            self.forget()

    def _asked(self, number: int | None, source: str | None) -> None:
        """A request was opened, by speech whose words are still to come, or by going on after a takeover."""
        if number is None:
            return
        self._stopped = False
        self._asked_anew()
        self._leftovers.numbered(self._now())
        if source == "resume" or (source is None and self._now() - self._resumed <= 0.2):
            self._resumed = -1.0  # only the first one belongs to that
            self._asks.complete(number)
        else:
            again = self._now() - self._back <= AGAIN_S
            self._asks.opened(number, self._now(), again=again)
            self._somebody_speaks()
        self._answer_asks()
        self._notice()
        self._notice_sound()
        self._poke()  # a step may have waited for the number

    def adopt_epoch(self, epoch: int) -> None:
        """A higher epoch means that Stop was pressed, even if its own message is still on the way."""
        if epoch <= self.epoch:
            return
        self.stop_acting(epoch)

    def stop_acting(self, epoch: int) -> None:
        """The person pressed Stop. The device has already dropped everything; so do we."""
        self.epoch = max(self.epoch, epoch)
        busy = self.task is not None
        if busy:
            self._refuse_the_rest()
        self._close_request()
        if busy:
            self._briefing.note(
                "The person pressed Stop. That request is over. Its last step may be half done."
            )
        self._confirm()  # with the new epoch

    def _close_request(self) -> None:
        """Ends the request, and drops what is still being said."""
        self._stopped = True
        self._leftovers.stop(self._now())
        self._left, self._late = None, frozenset()
        self._ended = self._reply = None
        if self.task is not None:
            self.log.add("stopped", self.task.id, self.task.rev)
        self._drop_request()
        self._asks.close()
        self._stop_timers()
        self._paused = False

    def stop_talking(self) -> None:
        """Ends spoken output only. The first version does not speak, so there is nothing to end."""
        self.counters["stop_talking"] += 1

    def forget(self) -> None:
        """Forgets the conversation, the pictures and the log, and ends the request."""
        self._dismiss()
        speech = self._speech.name
        self._drop_request()
        if speech is not None and self._speech.name not in (None, speech):
            self._asks.inherit(speech, self._speech.name)  # its number is still open
        self._gate.forget()
        self._unsettled = None
        self._speech.forget()
        self._noes.forget()
        self._old_noes, self._past, self._words_before = frozenset(), {}, ()
        if self._left is not None:
            self._left = replace(self._left, title="")
        self._ended = self._reply = None
        self._paused = False
        self.log.clear()
        self._delete_pictures()
        self._trail.clear()
        self._briefing.forget()
        self.conversation = Conversation.begin(self._prompt)

    def reconnected(self, runtime: Runtime, hello: m.Hello) -> None:
        """The device is back on a new connection. Anything not answered may or may not have run."""
        self.runtime, self._back = runtime, self._now()
        self._device_clock.forget()
        self._working = self._checking = self._tidying = False
        self._paused = False  # "resume" may have been lost. The device says it again if the person is busy
        self._old_view = self.frames.arrivals
        self._turns += 1
        self._close_turn()
        if hello.epoch > self.epoch:
            self.stop_acting(hello.epoch)
            return
        for step in list(self.steps.values()):
            if step.waiting or step.id in hello.waiting:
                ended = step.ends("unknown", self.frames.arrivals, self._now())
                self.steps[step.id] = replace(ended, assumed=True)
                self._note_result(self.steps[step.id])
        self._look_again()
        self._briefing.note("The connection was lost and is back. Look at the newest picture first.")
        self._go_on = self.task is not None
        if self.task is not None and self.task.announced:
            self._announce()
        elif self.task is None:
            self._repeat_end()
        self._asks.ignored_again()
        self._answer_asks()
        self._asks.notice_again()
        self._notice()
        self._speech.interrupt()
        self._open = dict.fromkeys(self._open, self._now())
        if self._unheard and not self._open and not self._speech.cut:
            self._ask_after(self.options.patience)
        else:
            self._listen_until(self.options.silence if self._speech.cut else self.options.patience)
        self._unheard = False
        self._maybe_check()
        self._poke()

    def disconnected(self) -> None:
        """The connection is gone. Nothing runs until the device is back."""
        now = self._now()
        others = [name for name, at in self._others.items() if now - at < self.options.silence]
        cut = [self._speech.name] if self._speech.cut and self._speech.name is not None else []
        for name in (*self._open, *others, *cut):
            self._way_out.cut(name)  # what is said meanwhile is lost
        silent = self.task is not None and self._way_out.cut_unheard()
        self._unheard = self.task is not None and (silent or bool(others))
        self._asks.cut_silent()
        self._others = {}
        self._turns += 1
        self._close_turn()
        self._stop_timers()
        self._listen_until(None)
        self._leave_view()
        self._working = self._checking = self._tidying = False
        self._drop_queue("the connection was lost")
        self._pin()
        self.frames.only_for_check()  # the device shows its screen again when it is back, if it comes back
        self._details.clear()
        self._detail_shown = None
        self.conversation = self.conversation.without_pictures()
        self._briefing.restart(None)

    # ---- words -------------------------------------------------------------------------------

    def _listen_until(self, delay: float | None) -> None:
        """Speech whose end got lost, with a connection for example, must not stay open for ever."""
        if self._silence_timer is not None:
            self._silence_timer.cancel()
        self._silence_timer = None
        if delay is None:
            return
        loop, now = asyncio.get_running_loop(), self._now()
        # Two sentences can overlap. The one that has been silent for longest comes first.
        being_said = {name: at for name, at in self._open.items() if name != self._asked_for}
        if being_said:
            name = min(being_said, key=being_said.__getitem__)
            wait = max(0.0, being_said[name] + delay - now)
            self._silence_timer = loop.call_later(wait, self._fell_silent, name)
        elif self._speech.cut:
            self._wait_for_answer(now + self.options.say_again)

    def _wait_for_answer(self, until: float) -> None:
        """Our question is open. Another sentence can fall silent meanwhile, and that holds the work too."""
        self._notice_long_silence()
        if self._way_out.held and self.task is not None and self.task.state != "asking":
            self._announce(state="asking")
        now = self._now()
        if now >= until:
            self._forget_cut()
            return
        ends = [at + self.options.silence for at in (*self._open.values(), *self._others.values())]
        wait = min([until, *(end for end in ends if end > now)]) - now
        self._silence_timer = asyncio.get_running_loop().call_later(wait, self._wait_for_answer, until)

    def _ask_after(self, delay: float) -> None:
        """Asks for a missing piece, even if nothing at all was recognised."""
        self._listen_until(None)
        self._silence_timer = asyncio.get_running_loop().call_later(delay, self._ask_to_repeat)

    def _fell_silent(self, name: str) -> None:
        if self._said_since(name):
            self._leave_unfinished(name)
        elif name in self._open:
            last = self._open[name]
            self._end_speech(name)
            newest, began = self._began
            if newest in self._open and began > last:
                self._way_out.began_after(newest, name)
        else:
            self._listen_until(self.options.silence)  # it was put aside. Something else may still be open

    def _leave_unfinished(self, name: str) -> None:
        """This speech never ended, but the person has said a whole sentence since. That one counts."""
        said = self._transcript.get(name)
        self._way_out.cut(name)
        self._way_out.heard_since(self._whole[0], name)
        self._shut(name)
        if self._speech.holds(name):
            self._speech.give_up()
        if said is not None and not said.aside:
            self._old_noes = self._old_noes | named_verbs(said.text)
        if self.task is not None and name in self.task.utterances:
            if self._turn is not None and name in self._turn.read:
                self._replace_work("cut")
            self._leave_unheard(name)
        self._go_on = self._finishing is None  # the model may have waited for the rest of it
        self._listen_until(self.options.silence)
        self._release()
        self._settle()
        self._maybe_check()
        self._answer_asks()
        self._poke()

    def _end_speech(self, name: str) -> None:
        said = self._transcript.get(name)
        self._others = {other: at for other, at in self._others.items() if other != name}
        self._lose_end(name)
        if said is None or said.aside or (self.task is None and wants_nothing(said.text)):
            self._shut(name)
            if self.task is not None and said is None and self._speech.was_asked():
                self._announce(state="asking")  # one more noise, and the question is still there
                return
            if self.task is not None:
                self._ask_to_repeat()  # the rest may have been about the work
                return
            self._listen_until(self.options.silence)  # it is for somebody else. Something may still be open
            self._release()
            self._settle()  # what waited for its end
            self._maybe_check()
            self._poke()
            return
        if self._speech.holds(name):
            self._ask_to_repeat()
        elif name in self._open:
            other = self._transcript.get(self._speech.name or "")
            if other is not None and other.aside and not self._speech.cut:
                self._speech.give_up()  # nobody waits for the end of talk with somebody else
            if self._speech.name is not None and not self._speech.cut:
                self._open = {**self._open, name: self._now()}  # after what is being said now
                self._listen_until(self.options.silence)
                return
            if self._speech.cut:
                self._leave_cut_words()
            self.counters["speech_lost"] += 1
            self._words_before = ()
            self._speech.adopt(name, self._as_part(m.WordUpdate(name, said.text, False)))
            self._ask_to_repeat()

    def _lose_end(self, name: str) -> None:
        """The end of this speech is missing. Nothing that was planned without it is sent any more."""
        self._way_out.cut(name)
        if self._way_out.closed and self._turn is not None:
            self._replace_work("cut")
            self._go_on = True  # once the person has said more

    def _ask_to_repeat(self) -> None:
        """The end of a sentence is missing. It may have said the opposite, so nothing is taken from it.

        The speech stays open: what the person says next is read together with it.
        """
        self.counters["speech_cut"] += 1
        self._listen_until(None)
        self._wait_for_answer(self._now() + self.options.say_again)
        self._asked_for = self._speech.name
        if self.task is None:
            if self._stopped or self._speech.name is None:
                return
            said = self._transcript.get(self._speech.name)
            if said is not None and said.aside:
                return  # it was for somebody else, and there is no work that the rest could change
            if self._asks.is_hopeless((self._speech.name,)):
                self._leave_cut_words()
                return
            self._open_task(m.WordUpdate(self._speech.name, self._speech.text, False))
        elif not self.task.announced and self._asks.is_hopeless(self.task.utterances):
            self._refuse_unnumbered()
            return
        if self._speech.name is not None:
            self._lose_end(self._speech.name)
            if (said := self._transcript.get(self._speech.name)) is not None and not said.aside:
                self._asks.accept((said.id,))  # the question is about these words
        self._speech.asked(self._now())
        self._asked_for = self._speech.name
        self._briefing.note("The end of the last sentence was not heard. The person was asked to repeat it.")
        self._announce(state="asking")
        self._say(m.Reply(UNHEARD), self.runtime.publish)

    def _forget_cut(self) -> None:
        """Nobody said it again. Earlier work still waits, unless the person has said something else since.

        Without earlier work, the request ends as ``failed``, because its time is up and not because of the
        unfinished words. Else the screen would be sent for another minute, until the device gives up.
        """
        self._leave_cut_words()
        self._listen_until(self.options.silence)  # something else may still be open
        if self.task is None:
            return
        if not self.task.utterances:
            if self.task.announced and self._asks.closing is not None:
                self.task = replace(self.task, title="")  # what nobody finished is not shown as a failure
                self._announce(state="failed")
            for name in self._long_silent():
                self._way_out.cut(name)  # nobody waits for its end from now on, but it may still go on
            self._drop_request()
            return
        if self._way_out.closed:
            if self.task.state != "asking":
                self._announce(state="asking")  # the question has to stay on the screen
            return
        if self.task.state == "asking":
            self._announce(state="working")  # the person has said something else since
        self._go_on = self._finishing is None
        self._settle()
        self._maybe_check()
        self._poke()

    def _take_words(self, update: m.WordUpdate, *, typed: bool, new: str | None = None) -> None:
        """``new`` is the part that was not known yet, if the words were joined to speech that was cut off."""
        if update.epoch is not None:
            if update.epoch < self.epoch:
                self.counters["words_ignored"] += 1
                return
            self.adopt_epoch(update.epoch)
        elif self._stopped:
            self.counters["words_ignored"] += 1  # the end of what was being said at Stop
            if update.final:
                self._old_noes = self._old_noes | negated_verbs(update.text)
            return
        if update.final:
            self._asks.finish_spared(update.utterance)
            self._not_for_us(*self._asks.not_ours)
        later = self._transcript.after_stop(update, active=self.task is not None)
        if later is None and update.final:
            self._old_noes = self._old_noes | negated_verbs(update.text)
        update = later or update
        before = self._transcript.get(update.utterance)
        if before is not None and before.final:
            if update.final and update.utterance in self._late:
                self._say_too_late(update.utterance)
            elif (
                update.final and before.aside and plain(update.text)
            ):  # forgotten while the person was speaking
                self._asks.finished(update.utterance)
                self._asks.leave_out(update.utterance)
                self._answer_asks()
            elif plain(update.text) not in ("", plain(before.text)):
                self._note_side_talk(update, ours=False)
            return
        if not self._says_more(update, before):
            self._notice_cut(update.utterance)
            return
        if self._overflows(update):
            return
        judged = self._transcript.update(update, active=self.task is not None, typed=typed)
        self._last_words = self._now()
        self.log.hears(update.utterance)
        if before is not None and before.aside and judged.relation is Relation.SAME:
            judged = Judgement(Relation.ASIDE, False)  # an update without words
        ours = judged.relation is not Relation.ASIDE
        if ours and before is not None and before.aside:
            self._asks.reconsider(update.utterance)
        if ours and self.task is None and self._asks.is_closed(update.utterance):
            # They ask for something, but the device has closed their number and refuses every step.
            self._transcript.stop(update.utterance)
            self._late = self._late | {update.utterance}
            self._note_side_talk(update, ours=False)
            if update.final:
                self._say_too_late(update.utterance)
            return
        self._late = self._late - {update.utterance}
        if ours:
            self._nudge_at, self._nudged = None, False
            if self._asked_for == update.utterance:
                self._asked_for = None
            if update.final:
                self._hear_yes(update)
        if not typed:
            self._asks.words(update.utterance, self._last_words)
        joined = new is not None and plain(new) != plain(update.text)
        self._hear(update, before, new if joined else None, ours=ours, typed=typed)
        self._notice_cut(update.utterance)  # before anything is sent because of these words
        self._note_side_talk(update, ours=ours)
        if update.final:
            self._shut(update.utterance)
        elif ours:
            self._open = {**self._open, update.utterance: self._last_words}
        if update.final:
            self._asks.finished(update.utterance)
        self._listen_until(self.options.silence)
        self._respond(judged, update)
        if ours and update.final:
            self._take_up()
        self._take_back_at_once(judged.relation, update.text, before.text if before is not None else "")
        self._release()
        if update.final:
            self._settle()
            self._maybe_check()
            self._answer_asks()
        self._notice()
        self._poke()
        self._do_not_wait()

    def _notice_cut(self, utterance: str) -> None:
        """The end can go missing in an update that has no new words."""
        if self._speech.holds(utterance) and (self._speech.cut or self._speech.lost):
            self._lose_end(utterance)

    def _note_side_talk(self, update: m.WordUpdate, *, ours: bool) -> None:
        """Speech that starts nothing, but goes on. Its end may still be about the work, and may get lost."""
        others = {name: at for name, at in self._others.items() if name != update.utterance}
        goes_on = not ours and not update.final
        self._others = {**others, update.utterance: self._now()} if goes_on else others

    def _put_aside(self, utterance: str) -> None:
        if utterance in self._open:
            self._others = {**self._others, utterance: self._open[utterance]}
        if self._whole[0] == utterance:
            self._whole = ("", -1.0)
        super()._put_aside(utterance)

    def _refuse_unnumbered(self) -> None:
        """The device takes nothing that comes of these words, so there is no use in working on them."""
        if self.task is None:
            return
        names = self.task.utterances
        speaking = [name for name in names if name in self._open]
        self._drop_request()
        self._late = self._late | set(speaking)
        if not speaking:
            self._say_too_late(names[-1] if names else "")

    def _say_too_late(self, utterance: str) -> None:
        self._late = self._late - {utterance}
        self.counters["too_late"] += 1
        # The words have no open number, so they cannot name a task of their own. The last one may be over.
        if (task := self._way_out.last_named(self.epoch)) is not None:
            self.runtime.publish(m.SAY, m.say_message(self.epoch, task, m.Reply(UNHEARD)))

    def _respond(self, judged: Judgement, update: m.WordUpdate) -> None:
        relation = judged.relation
        self.counters[f"words_{relation.value}"] += 1
        if relation is Relation.ASIDE:
            self._leave_out(update.utterance)
            return
        if relation is Relation.ABANDONED:
            self._abandon()
            return
        if relation is Relation.SAME and not update.final:
            return
        self._ready = self._ready - {update.utterance} | ({update.utterance} if judged.ready else set())
        if self.task is None:
            if self._transcript.get(update.utterance) is None or relation in (Relation.SAME, Relation.HOLD):
                return
            self._open_task(update)
            return
        if update.utterance not in self.task.utterances:
            self.task = replace(self.task, utterances=(*self.task.utterances, update.utterance)[-KEEP:])
        if relation is Relation.CHANGED:
            self._asks.accept((update.utterance,))
            self._change(update.text)
        elif relation is not Relation.SAME:
            self._doubt_done()
        elif self._last_end != "wait" and self._turn is None:
            # The model already dealt with these words. That they are now finished needs no answer.
            self._briefing.know_finished(update.utterance)

    def _open_task(self, update: m.WordUpdate) -> None:
        latest = self.frames.latest if self._has_current_picture() else None
        left, self._left = self._left, None
        task = Task(
            self._ids.task(),
            short_title(update.text),
            self._now(),
            frame=latest.number if latest is not None else None,
            utterances=(update.utterance,),
        )
        if left is not None and left.began is not None and not self._asks.is_settled(left.began):
            # The device still has that one. Another name would mean that its steps were for something else.
            task = replace(task, id=left.id, rev=left.rev + 1, announced=True, began=left.began)
        self.task = task
        self._asks.accept((update.utterance,))
        self._finishing = None
        self._go_on = False
        self._put_away_steps()
        self._last_end = "wait"
        self._pin()
        self.log.add("request", self.task.id, self.task.rev, text=update.text)
        self._replace_work("request")

    def _abandon(self) -> None:
        if self.task is None:
            return
        self.log.add("abandoned", self.task.id, self.task.rev)
        cut = [name for name in self.task.utterances if self._way_out.was_cut(name)]
        self._refuse_the_rest()
        self.task = replace(self.task, rev=self.task.rev + 1)
        self._dismiss()
        self._drop_request()
        for name in cut:
            self._unlearn(name)
        self._briefing.note("The person gave up the earlier request.")

    def _question_runs_out(self) -> bool:
        """After that, a "yes" cannot be the answer any more, and another order has nothing to do with it."""
        if self.task is None:
            return False
        if self._speaking or self._turn is not None:
            return True
        self.log.add("unanswered", self.task.id, self.task.rev)
        self._dismiss()
        self._drop_request()
        self._briefing.note("Nobody answered the question. That request is over.")
        return False

    def _put_away_steps(self) -> None:
        """The person may still be looking at a question about one of them."""
        waiting = {name: step for name, step in self.steps.items() if step.waiting}
        self._past = dict(list({**self._past, **waiting}.items())[-KEEP:])
        self.steps = {}

    def _drop_request(self) -> None:
        state = self.task.state if self.task is not None else ""
        self._unsettled = None if self._stopped and state else self._left_behind(state)
        self._stop_timers()
        self._asks.dropped()
        self._keep_noes()
        not_whole = self._not_whole()
        self._speech.outlive()  # "do not", Stop, "delete the files" must not delete them
        self.task = None
        self._put_away_steps()
        self._gate.end_work()
        self._start_clean()
        self._go_on, self._ready = False, frozenset()
        self._open = {}
        self._others = {}
        self._listen_until(self.options.say_again if self._speech.cut else None)
        self._transcript.close()
        self._seen_before = self.frames.arrivals
        self.frames.keep_for_check(set())
        self._replace_work("dropped")
        for name in not_whole:
            self._unlearn(name)
        if self._is_live:
            self._delete_shown()
            self._look_at_age()
