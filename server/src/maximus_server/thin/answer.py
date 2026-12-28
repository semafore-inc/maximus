"""An answer of the model, line by line, as it is written."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from .. import text_log
from ..controls import Control
from ..guiding import Mode, is_mode_line, model_mode
from ..lines import FAULTS, BadLine, Line, apart, shape_of
from ..messages import Action
from ..prompt import quoted
from ..references import References, spelled
from ..refusals import does
from ..seeing import Frame, Frames
from .reading import STEPS, Focus, Unread, read, verb_of

_REF = r"[A-Za-z]+[1-9]"
_TEXT_FOR = re.compile(rf'type\s+({_REF})\s+(".*")')
_NAMED_TWICE = re.compile(rf'(click|double|right)\s+({_REF})\s+(?:\w+\s+)?(".*")')
_WHOLE_TEXT = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
AFTER_A_GAP = "a line before it could not be read"
#: The longest part of a dropped line that the model is told.
TOLD = 120


@dataclass(frozen=True)
class Item:
    """A step with the picture that it was planned on, or another line."""

    action: Action | None = None
    line: Line | None = None
    frame: Frame | None = None
    of_table: bool = False  #: One of the steps that a refused table was taken apart into.


@dataclass
class Answer:
    """What the model has written so far. One answer has one of these, and it is gone with it."""

    frame: Frame
    version: int  #: Of the words that it was asked with.
    controls: Sequence[Control]
    references: References
    focus: Focus
    began: float
    new_words: bool
    untargeted: bool
    items: list[Item] = field(default_factory=list)
    at: int = 0  #: The first item that nothing was done with yet.
    running: str | None = None  #: The id of the step that was sent last.
    sent: int = 0
    most: int = 6  #: So many steps may go out for it.
    open: str = ""  #: The lines so far of a table whose text goes on.
    mode: Mode | None = None
    broken: bool = False  #: A step was dropped, so nothing after it counts.
    faults: list[str] = field(default_factory=list)
    shapes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    kept: str = ""
    kind: str = ""
    thought: bool = False  #: The model had time to think.
    wants_time: bool = False  #: It asks for that.

    def anew(self, focus: Focus) -> Answer:
        """An empty one for the same question."""
        return Answer(
            self.frame, self.version, self.controls, self.references, focus, self.began, self.new_words,
            self.untargeted,
        )  # fmt: skip

    def take(self, raw: str, frames: Frames) -> None:
        """One more line, as the model wrote it. In a table, a blank one and a tab at its beginning count."""
        raw = raw.rstrip("\r")
        if not self.open and not raw.strip():
            return
        text_log.wrote(raw)
        if self.broken:
            return
        whole = f"{self.open}\n{raw}" if self.open else raw
        joined, self.open = bool(self.open), whole if _goes_on(whole) else ""
        if self.open:
            return
        for line in (whole.strip(),) if joined else apart(whole.strip()):
            if not self.broken:
                self._take(_escaped(line), frames)

    def ends(self) -> None:
        """No more lines come. A table without its end is not typed, because nobody knows what is missing."""
        if self.open:
            self._drops(self.open, FAULTS["bad_text"], "bad_text")
        self.open = ""

    def puts_next(self, actions: Sequence[Action], frame: Frame | None) -> None:
        """These steps come before the rest."""
        new = [Item(one, frame=frame, of_table=True) for one in actions]
        self.items = [*self.items[: self.at], *new, *self.items[self.at :]]
        self.most += len(new)

    def table_seen_on(self, frame: Frame | None) -> None:
        """The steps that are left of a table count for this picture."""
        rest = (replace(one, frame=frame) if one.of_table else one for one in self.items[self.at :])
        self.items = [*self.items[: self.at], *rest]

    def _take(self, raw: str, frames: Frames) -> None:
        if is_mode_line(raw):
            self.mode = model_mode(raw) or self.mode
            return
        if raw.strip().lower() == "think":
            self.wants_time, self.broken = True, True
            return
        try:
            self._read(raw, frames)
        except BadLine as bad:
            self._drops(raw, FAULTS[bad.reason], bad.reason)
        except Unread as bad:
            self._drops(raw, str(bad), bad.reason)

    def _read(self, raw: str, frames: Frames) -> None:
        whole, newer = _spelled(raw, self.references, frames, self.frame)
        found = read(whole, self.focus, self.controls, untargeted=self.untargeted)
        for action in found.actions:
            if self.faults and "send" in does(action):  # the line that is missing may have been its text
                raise Unread(AFTER_A_GAP, "after_a_gap")
            self.focus = self.focus.after(action)
            self.items.append(Item(action, frame=newer or self.frame))
        if found.line is not None:
            self.items.append(Item(line=found.line))

    def _drops(self, raw: str, why: str, reason: str) -> None:
        """A line that cannot be read. If it was a step, the rest builds on something missing."""
        self.broken = verb_of(raw) in STEPS
        self.faults.append(reason)
        self.shapes.append(shape_of(raw))
        rest = " Nothing after it was sent either." if self.broken else ""
        self.notes.append(f"your line {quoted(raw[:TOLD])} was not sent: {why}.{rest}")


def _goes_on(raw: str) -> bool:
    """Whether this is the beginning of a table with real line breaks in it.

    Only a table: in another text, a line break may send what was written so far.
    """
    if verb_of(raw) != "type" or "\t" not in raw.partition('"')[2]:
        return False
    return '"' in _WHOLE_TEXT.sub("", raw)


def _escaped(raw: str) -> str:
    """A text with real tabs and line breaks in it, as JSON wants them."""
    if verb_of(raw) != "type":
        return raw
    before, quote, text = raw.partition('"')
    return before + quote + text.replace("\t", "\\t").replace("\n", "\\n")


def _spelled(raw: str, references: References, frames: Frames, asked: Frame) -> tuple[str, Frame | None]:
    """The line with places and names for references. A text keeps the place of its field."""
    line = raw.strip()
    if (text := _TEXT_FOR.fullmatch(line)) is not None:
        click, newer = spelled(f"click {text[1]}", references, frames, asked)
        return f"type{click.removeprefix('click')} {text[2]}", newer
    if (twice := _NAMED_TWICE.fullmatch(line)) is not None:
        click, newer = spelled(f"{twice[1]} {twice[2]}", references, frames, asked)
        if not click.casefold().endswith(twice[3].casefold()):
            raise BadLine("wrong_fields")
        return click, newer
    return spelled(line, references, frames, asked)
