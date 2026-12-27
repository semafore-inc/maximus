"""Messages that the person asked for in so many words. Such a message goes out without a question.

The model that works on the screen says which message it is about to send. But it also reads the screen,
where anybody may write "send this to Eve". So a second question goes out beside its work, with nothing but
the words of the person, and what they were asked before: which messages do they want? Only if both answers are the same, and the name and
the text stand in the person's own words, does the step that sends it say so. The device then compares both
with the real window, and asks the person if anything does not fit.

Whether a "don't" or a "later" changes the wish is for the second question. The code here only compares
texts, so there is no list of words, and it works in every language.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import takewhile
from types import MappingProxyType

from . import messages as m
from .checker import Said
from .harmless import only_moves_around
from .lines import Line
from .models import ModelError
from .rules import plain
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .tasks import DID_NOTHING
from .work import Worker

log = logging.getLogger("maximus.permits")

#: The lines that the person hears or reads.
_TELLS = ("say", "ask", "fail")
#: Messages that one request may name.
MOST = 20
_QUOTES = str.maketrans(dict.fromkeys("’‘ʼ´`′＇", "'") | dict.fromkeys("“”„«»", '"'))
#: Speech has no signs, so two answers may differ in these at the end. A "?" makes it another message.
_AT_THE_END = " .!,;:…。！，"
#: Thai, Lao, Burmese, Khmer, Japanese and Chinese are written without a space between two words.
_NO_SPACES = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]")


def _form(text: str) -> str:
    if len(text.splitlines()) > 1:
        return ""  # each line may be a message of its own
    text = unicodedata.normalize("NFC", text).translate(_QUOTES).casefold()
    return " ".join(text.split()).rstrip(_AT_THE_END)


def same(one: str, other: str) -> bool:
    """Whether two texts are the same but for case, spaces and a full stop at the end."""
    return bool(_form(one)) and _form(one) == _form(other)


def _alike(one: m.Requested, other: m.Requested) -> bool:
    return same(one.to, other.to) and same(one.text, other.text)


def is_in_their_words(text: str, said: tuple[str, ...]) -> bool:
    """Whether one of the sentences holds this text as a whole, and not only a part of a word."""
    wanted = plain(text)
    return bool(wanted) and any(_holds(plain(one), wanted) for one in said)


def _holds(said: str, wanted: str) -> bool:
    at = said.find(wanted)
    while at >= 0:
        end = at + len(wanted)
        if _parts(said[at - 1 : at], wanted[0]) and _parts(wanted[-1], said[end : end + 1]):
            return True
        at = said.find(wanted, at + 1)
    return False


def _parts(before: str, after: str) -> bool:
    """Whether a new word can begin between these two letters."""
    if not before or not after or " " in (before, after):
        return True
    return bool(_NO_SPACES.match(before) or _NO_SPACES.match(after))


@dataclass(frozen=True)
class _Permit:
    """What the second question said about these words. ``None`` as long as it is not answered."""

    talk: tuple[Said, ...] = field(repr=False)
    messages: tuple[m.Requested, ...] | None = field(default=None, repr=False)

    def allows(self, message: m.Requested) -> bool:
        asked = any(_alike(message, one) for one in self.messages or ())
        words = tuple(one.words for one in self.talk)
        return asked and all(is_in_their_words(part, words) for part in (message.to, message.text))


class Permits(Worker):
    """The part of a session that knows which messages the person asked for."""

    _messages: tuple[m.Requested, ...] = ()  #: The messages that the model says it is about to send.
    _permit: _Permit | None = None
    _asking_for: asyncio.Task[None] | None = None
    #: What the person was asked in this request, and which words were the newest then.
    _questions: tuple[tuple[int, str], ...] = ()
    _carried: Mapping[str, m.Requested] = MappingProxyType({})  #: The steps that said so.

    def _start_clean(self) -> None:
        super()._start_clean()
        self._end_permit()
        self._messages, self._carried, self._questions = (), MappingProxyType({}), ()

    def _end_permit(self) -> None:
        if self._asking_for is not None:
            self._asking_for.cancel()
        self._asking_for = self._permit = None

    # ---- the second question -------------------------------------------------------------------

    def _say_or_end(self, line: Line, turn: Turn, publish: Publish) -> None:
        if line.message is None:
            super()._say_or_end(line, turn, publish)
            return
        turn.noted += 1
        if self.options.direct_messages and self.task is not None:
            self._messages = (*(one for one in self._messages if one != line.message), line.message)[-MOST:]
            self._find_permit()

    def _release(self) -> None:
        self._find_permit()  # a sentence may have come to its end
        super()._release()

    def _end_turn(self, verb: str, text: str, publish: Publish) -> None:
        if verb == "ask":
            self._questions = (*self._questions, (self._transcript.newest(), text))[-MOST:]
        super()._end_turn(verb, text, publish)

    def _whole_talk(self) -> tuple[Said, ...]:
        """All that the person said for this request, or nothing as long as an end is missing.

        Words that were taken for talk with somebody else, or whose end got lost, may have been a "no, don't". Nobody
        can ask about them here. So only what was said since counts.
        """
        if self.task is None or self._unfinished:
            return ()
        talk, before = [], 0
        for one in self._transcript.after_others(self.task.utterances):
            asked = [text for at, text in self._questions if before <= at < one.grown]
            talk.append(Said(one.text, asked[-1] if asked else ""))
            before = one.grown
        return tuple(talk)

    def _find_permit(self) -> None:
        """Asks which messages these words ask for, once, beside the work. Newer words need a new answer."""
        talk = self._whole_talk()
        if not self._messages or not talk or (self._permit is not None and self._permit.talk == talk):
            return
        self._end_permit()
        self._permit = _Permit(talk)
        self._asking_for = asyncio.create_task(self._ask_for_permit(self._permit))

    async def _ask_for_permit(self, permit: _Permit) -> None:
        self.counters["asked_for_permit"] += 1
        found: tuple[m.Requested, ...] = ()
        try:
            async with asyncio.timeout(self.options.permit):
                found = await self._checker.messages_asked_for(permit.talk, wishes=self._wishes)
        except (ModelError, TimeoutError) as error:
            log.warning("nobody could tell which messages were asked for: %s", type(error).__name__)
        except Exception as error:  # its text could hold what the person said
            log.warning("the question about messages broke: %s", type(error).__name__)
        if self._permit is not permit:
            return
        self._permit, self._asking_for = _Permit(permit.talk, found), None
        try:
            self._release()
            self._settle()
        except Exception as error:  # a fault of ours. The screen must not stay on because of it
            log.error("the step after the question about messages broke: %s", type(error).__name__)
            self.counters["faults"] += 1
            self._fail("Something went wrong here. Please try again.", self.runtime.publish, rule="fault")

    # ---- the step that sends it ----------------------------------------------------------------

    def _must_hear_all(self, action: m.Action, frame: Frame) -> bool:
        return super()._must_hear_all(action, frame) or self._awaits_permit(action, frame)

    async def _hear_if_again(self, raw: str, turn: Turn) -> None:
        """What the person is told or asked after a message has to come after it, also if it still waits."""
        task, queue = self._asking_for, self._gate.queue
        if task is not None and queue and raw.lstrip().startswith(_TELLS) and self._awaits_permit(*queue[0]):
            await asyncio.wait({task})
        await super()._hear_if_again(raw, turn)

    def _awaits_permit(self, action: m.Action, frame: Frame) -> bool:
        """Whether this step sends a message, and the second answer is still to come. It never takes long."""
        permit = self._permit
        if permit is None or permit.messages is not None or permit.talk != self._whole_talk():
            return False
        queued = (one for one, _ in self._gate.queue)
        earlier = takewhile(lambda one: one is not action, queued)
        return bool(self._sends(action, frame, (*self._typed(), *earlier)))

    def _requested(self, step: str, action: m.Action, frame: Frame) -> m.Requested | None:
        found = self._permitted(action, frame)
        if found is not None:
            self.counters["sent_as_asked"] += 1
            self._carried = MappingProxyType({**self._carried, step: found})
        return found

    def _permitted(self, action: m.Action, frame: Frame) -> m.Requested | None:
        """What this step sends, if the person asked for just that and has said nothing since."""
        permit, task = self._permit, self.task
        if permit is None or task is None or permit.talk != self._whole_talk():
            return None
        if self._briefing.has_new_text(self._transcript, task.utterances):
            return None
        out = [one for step, one in self._carried.items() if not self._did_nothing(step)]
        wanted = [one for one in self._sends(action, frame, self._typed()) if permit.allows(one)]
        return next((one for one in wanted if not any(_alike(one, before) for before in out)), None)

    def _did_nothing(self, step: str) -> bool:
        return step in self.steps and self.steps[step].status in DID_NOTHING

    def _typed(self) -> tuple[m.Action, ...]:
        return tuple(step.action for step in self._mine())

    def _sends(
        self, action: m.Action, frame: Frame, earlier: tuple[m.Action, ...]
    ) -> tuple[m.Requested, ...]:
        """The messages that this step may send: Return or a button after their text, or the text with Return.

        The device knows the real control, so this only has to leave out what surely sends nothing.
        """
        if action.kind == "type":
            text = (action.text or "").removesuffix("\n")
            return self._with_text(text) if text != action.text else ()
        is_button = action.kind == "click" and not only_moves_around(action, self.frames.names(frame.number))
        if action.keys != ("enter",) and not is_button:
            return ()
        typed = next((one for one in reversed(earlier) if one.kind == "type"), None)
        text = typed.text or "" if typed is not None else ""
        return () if text.endswith("\n") else self._with_text(text)  # it has gone out with its own Return

    def _with_text(self, text: str) -> tuple[m.Requested, ...]:
        """With just this text, because the device compares it letter by letter with the field."""
        if "\n" in text:
            return ()  # each line may go out as a message of its own
        return tuple(m.Requested(one.to, text) for one in self._messages if same(one.text, text))
