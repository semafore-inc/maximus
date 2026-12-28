"""One line in the log for each answer, step, question to the person and end. None of them holds a word.

The lines are those of the old loop, so that both can be compared by the same reader.
"""

from __future__ import annotations

import logging
import re
from collections import Counter

from .. import messages as m
from ..seeing import Frame
from .request import Request, Step

answers = logging.getLogger("maximus.answers")
steps = logging.getLogger("maximus.steps")
questions = logging.getLogger("maximus.speed.question")

#: Answers that led to something.
_USED = frozenset({"step", "done", "ask", "fail", "shown", "note", "not for us", "think"})
#: The device gives its reasons as one word. Anything else could hold a word of the screen.
_REASON = re.compile(r"[a-z_]{1,40}")


def asked(frame: Frame, age: float | None, pictures: int) -> None:
    """The model is asked."""
    age_ms = round((age or 0.0) * 1000)
    questions.info(
        "a question: picture age %d ms, %d pictures in the last second, held by: none", age_ms, pictures
    )


def answered(
    kind: str, ms: float, request: Request, *,
    new_words: bool, faults: tuple[str, ...], shapes: tuple[str, ...], kept: str,
) -> None:  # fmt: skip
    """An answer came, and this was made of it."""
    why = "new words" if new_words else "a new picture"
    more = f", dropped: {', '.join(dict.fromkeys(faults))} [{'; '.join(shapes)}]" if faults else ""
    more += f", kept back: {kept}" if kept else ""
    person = "spoke" if request.speaking else "was quiet"
    answers.info(
        "an answer (%s) after %.0f ms, %s, %s, the person %s%s", kind, ms, why, _shows(request), person, more
    )


def _shows(request: Request) -> str:
    """How far the last step was when the model was asked."""
    if not request.inputs:
        return "no step yet"
    last = request.inputs[-1]
    if last.status == "unknown":
        return "the last step may have run"
    if last.status != "done":
        return "the last step did not run"
    return "the last step showed" if last.moved else "a step did not show yet"


def stepped(step: Step, last_words: float) -> None:
    """The result of a step."""
    reason = step.reason if _REASON.fullmatch(step.reason) else "other" if step.reason else ""
    how = f"{step.action.kind}, {step.status}" + (f" ({reason})" if reason else "")
    asked = ""
    if reason == "person_said_no":
        asked = ", asked: no (a serious name)"
    elif step.serious and step.status == "done":
        asked = ", asked: yes (a serious name)"
    steps.info(
        "step %s: %s, %.0f ms, sent %.0f ms after the last word%s",
        m.Ids.short(step.id), how, (step.ended - step.sent) * 1000, (step.sent - last_words) * 1000, asked,
    )  # fmt: skip


def checked(step: Step, now: float) -> None:
    """Whether a picture has shown a step."""
    shows, ms = {True: "yes", False: "no", None: "unsure"}[step.moved], (now - step.ended) * 1000
    steps.info("check of %s: %s, %.0f ms after it ended", m.Ids.short(step.id), shows, ms)


def asks_person(rule: str) -> None:
    """The person is asked something, for this reason."""
    steps.info("the person is asked (%s)", rule.split(" ")[0].split(":")[0])


def thinks(why: str) -> None:
    """The next step is thought about, for this reason."""
    steps.info("time to think about the next step (%s)", why)


def held(rule: str) -> None:
    """A step went back to the model, for this reason."""
    steps.info("a step was kept back (%s)", rule.split(" ")[0].split(":")[0])


def reviewed(judged: str, ms: float, *, says_done: bool) -> None:
    """The reviewer has answered, or could not."""
    when = "at the end" if says_done else "beside the work"
    answers.info("a review (%s) %s, after %.0f ms", judged, when, ms)


def ended(how: str, request: Request) -> None:
    """A request is over."""
    used = sum(kind in _USED for kind in request.answers)
    rest = Counter(kind for kind in request.answers if kind not in _USED)
    unused = ", ".join(f"{count} {kind}" for kind, count in sorted(rest.items())) or "none"
    answers.info(
        "a request (%s) asked %d questions, %d used; not used: %s", how, len(request.answers), used, unused
    )
