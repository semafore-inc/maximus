"""The mode of a request: whether the person wants it done, shown, watched for, or wants help doing it.

- ``do``: carry it out.
- ``show``: explain, point, highlight. Nothing is clicked, typed or pressed.
- ``help``: the person does it themselves. Point at the next control, wait until they have done it, go on.
- ``watch``: say when something has happened on the screen. No step at all.

The model is told the modes in rule 10 of ``prompt.py``, and may still answer with a click. This holds such a
step back, whatever the model says. It can only hold a step back; it never causes one.

Two things say which mode it is. The person's words, by the small English patterns below: a fast first sign,
there before the model has answered. And the model's own ``mode`` line, which it gives in any language. Where
the words say nothing, the model's line decides. Where both speak, the more cautious one counts, so neither a
missing pattern nor a wrong line can turn showing into doing.

Where neither speaks, nobody knows whether the person wants it done. English words that plainly ask for a step
settle it, see ``unsaid.py``. For all others, as in another language, no click, drag, text, key or app goes
out: the model is told once to write its line. If it still does not, a step that changes little goes out, and
the person is asked about any other.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

from . import messages as m
from .asking import asks_for_something
from .hearing import Utterance
from .intent import Watchful
from .messages import Action
from .once import once
from .prompt import NO_MODE
from .rules import plain
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .tasks import SAME_PLACE, Step, describe
from .unsaid import asks_to_know, changes_little, commands, goes_on, only_corrects


class Mode(Enum):
    """How a request is to be answered. See the module."""

    DO = "do"
    HELP = "help"
    SHOW = "show"
    WATCH = "watch"


#: The more cautious, the later: helping draws again and again, showing once, watching not until it happened.
_CAUTION = (Mode.DO, Mode.HELP, Mode.SHOW, Mode.WATCH)

#: Asks where something is, or how it is done. Not "show" alone: "show the ruler" asks to do it.
_SHOWS = re.compile(
    r"\b(?:(?:show|tell) me (?:where|how)|where(?: is| are|'s| do i| can i| to find)|"
    r"how (?:do|can|could|would|should) i|how to|point (?:at|to|out)|help me find)\b"
)
#: Asks to be told when something happens. Not "when it is finished, open it": that asks to do it.
_WATCHES = re.compile(
    r"\b(?:(?:tell|notify|alert|warn|ping) me (?:when|once|as soon as)|let me know (?:when|once|as soon as)|"
    r"say (?:so )?when|watch (?:this|that|the|my|for|until|out for)|keep (?:an eye on|watching))\b"
)
#: Asks to be led through it.
_LED = (
    r"(?:walk|talk|guide|lead) me through|guide me|step by step|"
    r"teach me|(?:let me|i will|i'll|i want to|i would like to|i'd like to) do (?:it|that|this) myself"
)
#: The same, or "help me". Not "help me find": that asks where it is.
_HELPS = re.compile(rf"\b(?:help me (?!find\b)(?:to )?\w+|{_LED})\b")
_IS_LED = re.compile(rf"\b(?:{_LED})\b")
#: The person does it, and Maximus does not. Also "wait", which stops what is going on.
_BY_THEMSELVES = re.compile(
    r"\b(?:myself|ourselves|on (?:my|our) own|understand|learn|wait|stop|hold on|let me)\b"
)
#: Asks for what is going on already. It says nothing new about the mode.
_ONWARD = re.compile(r"\b(?:keep (?:going|working)|carry on|go on|continue)\b")
_ASKS = ((_SHOWS, Mode.SHOW), (_WATCHES, Mode.WATCH), (_HELPS, Mode.HELP))
#: Asks to do it after all: "okay, change it", "do it for me". Not after "to" or "I", as in
#: "where do I change it".
_DOES = re.compile(
    r"\b(?:(?<!\bhow to )(?<!\bi )do (?:it|that|this|so)(?! myself)|go ahead|for me|(?<!\bto )(?<!\bi )"
    r"(?:change|click|press|turn|switch|set|open|enable|disable|toggle|select|check|uncheck|tick|pick|choose|"
    r"use|make|fix|start|close|move|put) (?:it|that|this|them|those))\b"
)
#: Before words that ask to be told, what was said first is taken back: "open it, no, just tell me when".
_TAKES_BACK = re.compile(r"\b(?:no|not|dont|don't|never mind|actually|instead)\b")
_MODE_LINE = re.compile(r'mode\s+"?(do|help|show|watch)"?')

#: What the model is told about a step that is not sent in a mode.
ONLY_SHOWN = (
    "the person only asked to be shown it, not to have it done. Answer with point, highlight or say, and "
    "change nothing until they ask you to do it"
)
ONLY_HELPED = (
    "the person does it themselves and only asked to be guided. Point at the control, say what to do with "
    "it, and go on when they have done it"
)
ONLY_WATCHED = (
    "the person only asked to be told when it happens. Answer wait and what for until a picture shows it, "
    "then tell them with say and answer done"
)
_WHY = {Mode.SHOW: ONLY_SHOWN, Mode.HELP: ONLY_HELPED, Mode.WATCH: ONLY_WATCHED}
#: The same where nobody has given the mode.
MODE_MISSING = (
    "nobody knows yet whether the person wants it done or only shown. Begin your answer with your mode line, "
    "such as mode do or mode show, and then write the steps again"
)
STILL_MISSING = "you did not give the mode of the request, so the person is asked whether you should do it"
POINTED = ". It was pointed at instead, so do not point at it again"
_PLACED = frozenset({"click", "double_click", "right_click"})


_THANKS = re.compile(r"(?: (?:please|thanks|thank you|maximus))+$")


@dataclass(frozen=True)
class Said:
    """One sentence of a request. ``yes`` if it agrees to a question of ours.

    ``agreed`` if that question was whether to do a step, because nobody had given the mode.
    """

    text: str
    typed: bool = False
    yes: bool = False
    agreed: bool = False


@dataclass(frozen=True)
class Guidance:
    """The mode of one part of a request: of these sentences, as they are worded now."""

    part: tuple[tuple[str, int, bool], ...] = ()
    words: Mode | None = None  #: What the person's words say. ``None`` if they say nothing.
    model: Mode | None = None  #: What the model's own line says, once it has read all of this part.
    settled: bool = False  #: Whether the words leave no doubt that the person means what ``mode`` says.
    asking: tuple[tuple[str, int, bool], ...] = ()  #: Those of the sentences that ask for something.


@once
def _sentence(text: str) -> Mode | None:
    """The mode that one sentence asks for. ``None`` if it has no such words."""
    # Quoted content is data to enter, never a request to change interaction mode.
    text = re.sub(r'"(?:\\.|[^"\\])*"|“[^”]*”|‘[^’]*’', " ", text)
    words = plain(text)
    found = [(mode, one) for pattern, mode in _ASKS for one in pattern.finditer(words)]
    asked = [(one.end(), one.start(), mode) for mode, one in found]
    if not asked:
        return Mode.DO if _DOES.search(words) else None
    end, _, mode = max(asked)
    first = words[: min(start for _, start, _ in asked)]
    if _DOES.search(words, end) or (mode is Mode.WATCH and _acts_first(first)):
        return Mode.DO
    return mode


def _only_help_me(text: str) -> bool:
    """Whether nothing but a "help me" asks to be led. In the middle of a task, that mostly means: do it.

    Not "no, help me do it myself": that takes the task back.
    """
    words = plain(text)
    takes_over = _IS_LED.search(words) or _TAKES_BACK.search(words) or _BY_THEMSELVES.search(words)
    return _sentence(text) is Mode.HELP and not takes_over


def _without_thanks(text: str) -> str:
    """The words of a sentence without a "please" at its end, which takes back no mode."""
    return _THANKS.sub("", plain(text))


def _acts_first(before: str) -> bool:
    """Whether a sentence asks to do something, and then to be told: "press start and tell me when"."""
    return asks_for_something(before) and not _TAKES_BACK.search(before)


def _lifts(mode: Mode | None, said: Said) -> bool:
    """Whether a sentence without such words asks to do it after all.

    While the person is led through it, they say much that asks for nothing new: "okay, I clicked it".
    """
    if mode in (Mode.SHOW, Mode.WATCH):
        return asks_for_something(said.text, typed=said.typed)
    return False


def from_words(said: Iterable[Said]) -> Mode | None:
    """What the person's words say about the mode of a request. ``None`` if they say nothing.

    ``said`` are its sentences, the oldest first. The newest one that asks for anything decides. A noise or
    a "thanks" after it changes nothing. A yes to a question of ours asks to do what was only shown. Once
    something is to be done, a "help me" alone does not turn that into a lesson.
    """
    mode: Mode | None = None
    works = False
    for one in said:
        if one.yes and mode is Mode.SHOW:
            mode = Mode.DO
        asked = _sentence(one.text)
        if works and _only_help_me(one.text):
            continue
        if asked is not None:
            mode = asked
        elif _lifts(mode, one):
            mode = Mode.DO
        asks = mode is None and asks_for_something(one.text, typed=one.typed)
        works = mode is Mode.DO or (mode is None and (works or asks))
    return mode


def _asks_anew(one: Said) -> bool:
    """Whether a sentence is more than a noise or a "thanks", so that the mode may be another one now."""
    return one.yes or _sentence(one.text) is not None or asks_for_something(one.text, typed=one.typed)


def _only_goes_on(text: str) -> bool:
    """Whether a sentence asks to go on, and to be told or shown nothing: "nothing, keep going"."""
    return _ONWARD.search(plain(text)) is not None and _sentence(text) is None and not asks_to_know(text)


def settled(said: Iterable[Said], before: bool = False) -> bool:
    """Whether the words alone say what the person wants, so that the model need not write its line.

    The newest sentence that asks for anything decides. A correction in English changes nothing about it, also
    if it comes ``before`` anything else: the request that ended just now was one to be carried out.
    """
    known, last = before, ""
    for one in said:
        if known and (_only_help_me(one.text) or _only_goes_on(one.text)):
            continue
        if one.agreed or _sentence(one.text) is not None or commands(one.text):
            known = True
        elif not one.yes and _asks_anew(one):
            known = known and (only_corrects(one.text) or goes_on(last, one.text))
        last = one.text
    return known


def only_shows(said: Iterable[tuple[str, bool]]) -> bool:
    """Whether the words of a request only ask to be shown something."""
    return from_words(Said(text, typed) for text, typed in said) is Mode.SHOW


def is_mode_line(raw: str) -> bool:
    """Whether the model meant to give the mode with this line."""
    return raw.split(maxsplit=1)[:1] == ["mode"]


def model_mode(raw: str) -> Mode | None:
    """The mode that a line of the model gives, such as ``mode show``. ``None`` if it is none of the four."""
    found = _MODE_LINE.fullmatch(raw.strip())
    return Mode(found.group(1)) if found else None


def decide(words: Mode | None, model: Mode | None) -> Mode:
    """The mode that counts: the more cautious of the two, and ``do`` if neither says anything."""
    return max((words or Mode.DO, model or Mode.DO), key=_CAUTION.index)


def permits(mode: Mode, action: Action) -> bool:
    """Whether a step may go out in a mode. Outside ``do`` only what changes nothing: a drawing, a scroll."""
    if mode is Mode.DO or action.draws:
        return True
    return action.kind == "scroll" and mode is not Mode.WATCH


def instead(mode: Mode, action: Action) -> Action | None:
    """What is drawn in place of a step that the mode does not permit. ``None`` if nothing would make sense.

    A click has a place that can be pointed at, and a drag two. A key, a text or an app has none. While
    watching nothing is drawn either: the person asked to be told, and uses the computer meanwhile.
    """
    if mode not in (Mode.SHOW, Mode.HELP) or action.target is None:
        return None
    if action.kind in _PLACED:
        return Action("point", x=action.x, y=action.y, text=action.target.label)
    if action.kind == "drag":
        return Action("arrow", x=action.x, y=action.y, x2=action.x2, y2=action.y2, text=action.target.label)
    return None


def may_go(action: Action) -> bool:
    """Whether a step changes nothing, so that it may go out for a request to be shown something."""
    return permits(Mode.SHOW, action)


def _same_place(one: Action, other: Action) -> bool:
    """Whether two drawings begin at about the same place."""
    if not (one.draws and other.draws) or None in (one.x, one.y, other.x, other.y):
        return False
    across, down = (one.x or 0) - (other.x or 0), (one.y or 0) - (other.y or 0)
    return abs(across) <= SAME_PLACE and abs(down) <= SAME_PLACE


class Guided(Watchful):
    """The part of a session that knows the mode of the request, and holds the model's steps to it."""

    _guidance: Guidance = Guidance()
    _to_do: tuple[str, bool] = ("", False)  # the newest request, and whether it is known to be one to do
    _did_before: bool = False  # the same for the one before it
    _written: tuple[Turn, Mode] | None = None  # the mode line of an answer. It binds all of that answer
    _reminded: tuple[tuple[str, ...], int] = ((), 0)  # the sentences and question of the last reminder
    _mode_put: str = ""  # the question whether to do a step, asked because nobody had given the mode
    _mode_told: tuple[str, Mode] | None = None  # the request and mode that the model was told last
    _stand_ins: frozenset[str] = frozenset()  # drawings that we made of steps which the mode did not permit

    def _start_clean(self) -> None:
        super()._start_clean()
        self._stand_ins = frozenset()
        self._written, self._reminded, self._mode_put = None, ((), 0), ""

    def _guide(self) -> Guidance:
        """The mode of the request as it is worded now. It is decided anew only when its sentences change."""
        task = self.task
        if task is None:
            return Guidance()
        heard = map(self._transcript.get, self._transcript.newest_last(task.utterances))
        said = [u for u in heard if u is not None and not u.aside]
        # Not the words themselves: nothing here may hold them once the person has had them forgotten.
        part = tuple((u.id, hash(plain(u.text)), u.id in self._yeses) for u in said)
        if part != self._guidance.part:
            if self._to_do[0] != task.id:
                self._did_before, self._to_do = self._to_do[1], (task.id, False)
            sentences = [self._as_said(u) for u in said]
            asking = tuple(
                (name, hash(_without_thanks(one.text)), yes)
                for (name, _, yes), one in zip(part, sentences, strict=True)
                if _asks_anew(one)
            )
            known = settled(sentences, self._did_before)
            self._guidance = Guidance(part, from_words(sentences), self._still_do(asking), known, asking)
            self._to_do = (task.id, self._is_to_do(self._guidance))
        return self._guidance

    @staticmethod
    def _is_to_do(guidance: Guidance) -> bool:
        known = guidance.settled or guidance.model is not None
        return known and decide(guidance.words, guidance.model) is Mode.DO

    def _as_said(self, heard: Utterance) -> Said:
        question = self._yeses.get(heard.id)
        agreed = bool(question) and question == self._mode_put
        return Said(heard.text, heard.typed, question is not None, agreed)

    def _still_do(self, asking: tuple[tuple[str, int, bool], ...]) -> Mode | None:
        """A "thanks" or a noise does not take back that it is to be done. Other modes are given anew."""
        before = self._guidance
        return Mode.DO if before.model is Mode.DO and before.asking == asking else None

    @property
    def _mode(self) -> Mode:
        guidance = self._guide()
        return decide(guidance.words, guidance.model or self._line_now)

    @property
    def _line_now(self) -> Mode | None:
        """The mode line of the answer that is being read, also if newer words have come meanwhile."""
        return self._written[1] if self._written is not None and self._written[0] is self._turn else None

    @property
    def _is_known(self) -> bool:
        """Whether the person's words or the model have given the mode of the request."""
        guidance = self._guide()
        return guidance.settled or guidance.model is not None or self._line_now is not None

    @property
    def _bar_mode(self) -> str | None:
        """What the bar is told with the request. Nothing for ``do``, as before there were modes."""
        mode = self._mode
        return None if mode is Mode.DO else mode.value

    def _tell_mode(self) -> None:
        """Puts the mode that the words give into the model's next message, when it is another than before."""
        task, told = self.task, self._mode_told
        if task is None:
            return
        words = self._guide().words
        bound = told is not None and told[1] is not Mode.DO
        if words is not None and told != (task.id, words) and (words is not Mode.DO or bound):
            self._mode_told = (task.id, words)
            self._briefing.mode(words.value)
        elif words is None and told is not None and bound and told[0] != task.id:
            self._mode_told = None
            self._briefing.mode(NO_MODE)  # or the mode of the request before would seem to hold

    def _reads_mode(self, raw: str, turn: Turn) -> bool:
        """Takes the model's own mode from a line. ``False`` if the line is about something else."""
        if not is_mode_line(raw):
            return False
        mode, task = model_mode(raw), self.task
        if mode is None:
            self._drop(turn, "bad_mode")
            return True
        turn.lines.append(raw)
        self.counters["lines"] += 1
        self._written = (turn, mode)
        # Later it counts only for words that the model has read. For newer ones it is asked again.
        if task is not None and not self._briefing.has_new_text(self._transcript, task.utterances):
            self._guidance = replace(self._guide(), model=mode)
            self._to_do = (task.id, self._is_to_do(self._guidance))
        return True

    def _out_of_mode(self, action: Action) -> bool:
        """Whether the mode of the request does not permit this step."""
        return self.task is not None and not permits(self._mode, action)

    def _goes_past_a_watch(self, action: Action) -> bool:
        """Whether a step is neither held back nor ends anything because the model waits for the screen.

        A step that the mode forbids is dropped at once. And who is led through something waits for the
        next pointer while they use the computer.
        """
        blocked = self._out_of_mode(action) or self._lacks_a_line(action)
        return blocked or (action.draws and self._mode is Mode.HELP)

    def _lacks_a_line(self, action: Action) -> bool:
        """Whether a step has to wait for the model's mode line. It is told once for the same sentences."""
        if self.task is None or action.draws or action.kind == "scroll" or self._is_known:
            return False
        return self._reminded[0] != self.task.utterances or self._reminded[1] == self.counters["asked"]

    def _off_intent(self, action: Action, frame: Frame, publish: Publish) -> bool:
        """Also asks the person about a step that may matter, if nobody has given the mode by now.

        This is the last look before a step goes out, so its sentence is over.
        """
        if self.task is None or action.draws or action.kind == "scroll" or self._is_known:
            return super()._off_intent(action, frame, publish)
        if changes_little(action, self.frames.names(frame.number)):
            return super()._off_intent(action, frame, publish)
        self._block(action, "mode_unsaid", STILL_MISSING)
        self._not_done()
        question = f"I am not sure that you want me to do this: {describe(action)}. Shall I do it?"
        self._pause(question, publish)
        if self._question == question:
            self._mode_put = question
        return True

    def _keep_to_mode(self, action: Action, frame: Frame, publish: Publish) -> bool:
        """Blocks a step that the mode does not permit, and points at its place instead where it has one."""
        if self._lacks_a_line(action) and self.task is not None:
            self._reminded = (self.task.utterances, self.counters["asked"])
            self._block(action, "mode_unknown", MODE_MISSING)
            return True
        if not self._out_of_mode(action):
            if action.draws:
                self._clear_stand_in(action, frame, publish)
            return False
        mode = self._mode
        drawn = instead(mode, action)
        if drawn is not None and self._drawn_at(drawn):
            drawn = None
        self._block(action, f"mode_{mode.value}", _WHY[mode] + (POINTED if drawn is not None else ""))
        if drawn is not None:
            before = frozenset(self.steps)
            self._send(drawn, frame, publish)
            self._stand_ins = self._stand_ins | (frozenset(self.steps) - before)
        return True

    def _drawn_at(self, drawing: Action) -> list[Step]:
        """What was drawn for this request at the place of a drawing."""
        task = self.task
        return [
            s for s in self.steps.values() if task and s.task == task.id and _same_place(s.action, drawing)
        ]

    def _clear_stand_in(self, drawing: Action, frame: Frame, publish: Publish) -> None:
        """The model points at the place itself, in its own words. Ours goes, so that there are not two."""
        ours = [s for s in self._drawn_at(drawing) if s.id in self._stand_ins]
        if ours:
            self._stand_ins = self._stand_ins - {s.id for s in ours}
            self._send(Action("clear", ids=tuple(s.short for s in ours)), frame, publish)

    def _drop(self, turn: Turn, reason: str, count: int = 1) -> None:
        """Counts a line that was not in the format. :class:`~maximus_server.work.Worker` does it."""
        raise NotImplementedError

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        """Sends a step. :class:`~maximus_server.work.Worker` does it."""
        raise NotImplementedError


def with_mode(message: dict[str, Any], mode: str | None) -> dict[str, Any]:
    """A message with the mode of its request, if it has one to tell."""
    return message if mode is None else {**message, "mode": mode}
