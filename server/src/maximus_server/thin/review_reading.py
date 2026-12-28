"""Reads the answer to a review. It forgives the form, and never guesses that something is finished."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .reviewing import Judged

MAX_TEXT = 300  #: Of a note, a question or a part.
_THOUGHTS = re.compile(r"<think>.*?(?:</think>|\Z)", re.DOTALL | re.IGNORECASE)
#: What models put around a line: marks of a list, bold letters, code, and a word for what comes.
_AROUND = re.compile(
    r"^(?:[-+*•>#\s]|\d+[.)]\s)*(?:(?:verdict|answer|result|status)\s*[:=]\s*)?", re.IGNORECASE
)
_PART = re.compile(r"(shown|missing|unsure)\b[\s:=–—-]*(.*)", re.IGNORECASE)
_VERDICT = re.compile(r"(finished|going[ _-]?on|off[ _-]?track|ask)\b(.*)", re.IGNORECASE)
#: A second part on the same line.
_MORE_PARTS = re.compile(r"\b(?:shown|missing|unsure)\b[\s:]*[\"“]", re.IGNORECASE)
_QUOTES = "\"“”„«»'`"
_NAMES = {
    "finished": Judged.FINISHED,
    "goingon": Judged.GOING_ON,
    "offtrack": Judged.OFF_TRACK,
    "ask": Judged.ASK,
}


class Unclear(ValueError):
    """An answer that says nothing usable. The text never repeats it."""


@dataclass(frozen=True)
class Answer:
    """What the model wrote, before anybody asks whether it can be so."""

    judged: Judged
    said: str = ""  #: The note or the question.
    shown: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    unsure: tuple[str, ...] = ()


def read(text: str, *, complete: bool) -> Answer:
    """Reads an answer. Raises :class:`Unclear` if it has no verdict, or one that says nothing."""
    if not complete:
        raise Unclear("it was cut off")
    lines = [_bare(line) for line in _THOUGHTS.sub("", text).splitlines()]
    found_parts = [found for line in lines if (found := _PART.fullmatch(line))]
    parts = [(found[1].lower(), clean(found[2])) for found in found_parts]
    shown, missing, unsure = (
        tuple(what for how, what in parts if how == name) for name in ("shown", "missing", "unsure")
    )
    judged, said = _one_of([verdict for line in lines if (verdict := _verdict(line)) is not None])
    seen = tuple(filter(None, shown))
    if judged is Judged.FINISHED:
        if not seen:
            raise Unclear("it does not say which parts of the request are shown")
        if not all(_is_plain(line) for line in lines if line):
            raise Unclear("it says more than the form allows, so it may not be finished")
    if judged in (Judged.OFF_TRACK, Judged.ASK) and not said:
        raise Unclear("it does not say what to do or to ask")
    return Answer(judged, said, seen, missing, unsure)


def clean(text: str) -> str:
    """One short line without the quotes around it."""
    line = " ".join("".join(sign if sign.isprintable() else " " for sign in text).split())
    line = line.strip().strip("*").strip()
    if line[:1] in _QUOTES or line[-1:] in _QUOTES:
        whole = len(line) > 1 and line[0] in _QUOTES and line.rstrip(".")[-1] in _QUOTES
        line = line.rstrip(".")[1:-1] if whole else line
    return line.replace('\\"', '"')[:MAX_TEXT].strip()


def _bare(line: str) -> str:
    return _AROUND.sub("", line.replace("**", "").strip().strip("`"), count=1).strip()


def _is_quoted(text: str) -> bool:
    return len(text) > 1 and text[0] in _QUOTES and text.rstrip(".")[-1:] in _QUOTES


def _is_plain(line: str) -> bool:
    """Whether a line is in the form, word for word. Any other one may say that something is missing."""
    if _verdict(line) is not None:
        return True
    part = _PART.fullmatch(line)
    if part is None:
        return False
    is_one = _is_quoted(part[2].strip()) and _MORE_PARTS.search(part[2]) is None
    return is_one or part[1].lower() != "shown"  # the others speak against it in any form


def _verdict(line: str) -> tuple[Judged, str] | None:
    """The verdict of a line, or ``None`` if it is something else, such as a sentence that begins like one."""
    found = _VERDICT.fullmatch(line)
    if found is None:
        return None
    judged = _NAMES[re.sub(r"[ _-]", "", found[1].lower())]
    rest = found[2].strip()
    if judged is Judged.FINISHED:  # "finished with the first half" is no such verdict
        return None if rest.strip(" .!") else (judged, "")
    if judged is Judged.ASK and rest and not (_is_quoted(rest) or rest[0] in ":=-–—" or rest.endswith("?")):
        return None
    said = clean(rest.lstrip(" :=-–—"))
    return judged, "" if judged is Judged.GOING_ON else said


def _one_of(verdicts: list[tuple[Judged, str]]) -> tuple[Judged, str]:
    """The last verdict. If there are several, "finished" is not certain, and the last other one counts."""
    if not verdicts:
        raise Unclear("it has no verdict")
    others = [one for one in verdicts if one[0] is not Judged.FINISHED]
    return (others or verdicts)[-1]
