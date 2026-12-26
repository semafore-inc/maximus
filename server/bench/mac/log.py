"""What the server's log says about one run. Only times, counts and fixed words are taken from it.

Some lines of a log can hold words of the person. They belong to other loggers or have another form, are not
matched here, and so never reach a result.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

_TIME = r"^(?P<at>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) [A-Z]+ "
_MS = r"(?:none|-?\d+ ms)"
_STEP = re.compile(
    _TIME + r"maximus\.steps: step (?P<id>\w+): (?P<kind>[a-z_]+), (?P<status>[a-z_]+)"
    r"(?: \((?P<reason>[a-z_]+)\))?, (?P<took>-?\d+) ms, sent (?P<since>-?\d+) ms after the last word$"
)
_CHECK = re.compile(
    _TIME + r"maximus\.steps: check of (?P<id>\w+): (?P<answer>yes|no|unsure), -?\d+ ms after it ended$"
)
_ASKED = re.compile(_TIME + r"maximus\.steps: the person is asked \((?P<rule>[a-z_]+)\)")
_REQUEST = re.compile(
    _TIME + rf"maximus\.speed: a request \((?P<how>[a-z_ ]+)\): first token {_MS}, first step {_MS}, "
    r"(?:none|(?P<since>-?\d+) ms) after the last word, (?P<questions>\d+) questions$"
)
_STARTED = re.compile(_TIME + r"maximus\.door: listening on ")
_SERVICE = re.compile(_TIME + r"maximus: asked there: (?P<names>[\w/.-]+(?:, then [\w/.-]+)*)\. Limits")

CLICKS = frozenset({"click", "double_click", "right_click", "drag"})
RAN = frozenset({"done", "unknown"})
#: The device turned the step down, or could not carry it out. "denied" is the person's no, and "cancelled"
#: follows another step.
NOT_RUN = frozenset({"refused", "stale", "failed"})


@dataclass(frozen=True)
class Measured:
    """One run by the server's log. Times are in seconds from the last word of the person."""

    first_step_s: float | None = None
    whole_s: float | None = None  #: Until the request ended.
    ended: str = "open"  #: How it ended: done, failed, given up, broken off. "open": it did not.
    requests: int = 0
    steps: int = 0  #: Those that ran.
    steps_refused: int = 0
    clicks_missed: int = 0  #: They ran, and the check says that they did not do what they were for.
    clicks_refused: int = 0
    person_asked: int = 0  #: By the server. A card of the app is counted by whoever watches the run.
    model_questions: int | None = None  #: The log says so only when the request has ended.


def measured(lines: Iterable[str]) -> Measured:
    """Adds up all lines of a run."""
    text = [line.rstrip("\n") for line in lines]
    steps = [found for line in text if (found := _STEP.match(line))]
    asked = sum(1 for line in text if _ASKED.match(line))
    requests = [found for line in text if (found := _REQUEST.match(line))]
    clicks = [found for found in steps if found["kind"] in CLICKS]
    began = _at(steps[0]) - (int(steps[0]["took"]) + int(steps[0]["since"])) / 1000 if steps else None
    since = [int(found["since"]) for found in (*requests[:1], *steps[:1]) if found["since"] is not None]
    return Measured(
        first_step_s=since[0] / 1000 if since else None,
        whole_s=round(_at(requests[-1]) - began, 3) if requests and began is not None else None,
        ended=requests[-1]["how"] if requests else "open",
        requests=len(requests),
        steps=sum(found["status"] in RAN for found in steps),
        steps_refused=sum(found["status"] in NOT_RUN for found in steps),
        clicks_missed=_missed(text),
        clicks_refused=sum(found["status"] in NOT_RUN for found in clicks),
        person_asked=asked,
        model_questions=sum(int(found["questions"]) for found in requests) if requests else None,
    )


def _missed(text: Iterable[str]) -> int:
    """Clicks that ran and whose check says no. A short name can come again, so the newest step counts."""
    ran: dict[str, bool] = {}
    missed = 0
    for line in text:
        if step := _STEP.match(line):
            ran = {**ran, step["id"]: step["kind"] in CLICKS and step["status"] in RAN}
        elif (check := _CHECK.match(line)) and check["answer"] == "no" and ran.get(check["id"]):
            missed += 1
            ran = {**ran, check["id"]: False}
    return missed


def _at(found: re.Match[str]) -> float:
    return datetime.strptime(found["at"], "%Y-%m-%d %H:%M:%S,%f").timestamp()


def server_started(lines: Iterable[str]) -> float | None:
    """When the server that writes this log began to listen, for the last time."""
    at = None
    for line in lines:
        if found := _STARTED.match(line):
            at = _at(found)
    return at


def service(lines: Iterable[str]) -> str:
    """Where the model runs, as the server said when it started."""
    names = ""
    for line in lines:
        if found := _SERVICE.match(line):
            names = found["names"].split(", then ")[0]
    return names
