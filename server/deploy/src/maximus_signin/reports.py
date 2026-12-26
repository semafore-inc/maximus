"""What the server says about the time in which requests were open. It is never asked of the Mac."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

#: How the server begins such a line of its output. No other program there can begin a line.
MARK = "MAXIMUS_OPEN "
#: A clock that is further ahead than this is not believed. Its reports would hide the time after them.
AHEAD = 120.0
#: No session lasts longer, so no report may say so.
MOST = 7 * 86400
NOTHING: Mapping[str, Report] = MappingProxyType({})


@dataclass(frozen=True)
class Report:
    """Seconds with an open request since a session began, as known ``at`` some time."""

    seconds: float
    at: float
    over: bool = False  #: The session has ended, so this is the last word.

    def until(self, now: float) -> float:
        """The seconds up to now. What came after the report is not known, so it counts as open."""
        return self.seconds if self.over else self.seconds + max(0.0, now - self.at)


def from_answer(found: Any, at: float) -> Mapping[str, Report]:
    """The reports in one message. What is not well formed is left out, and so counts as missing."""
    if not isinstance(found, dict):
        return NOTHING
    reports: dict[str, Report] = {}
    for kind in ("open", "over"):
        times = found.get(kind)
        for name, seconds in times.items() if isinstance(times, dict) else ():
            if _is_time(seconds, MOST):
                reports[name] = Report(float(seconds), at, over=kind == "over")
    return reports


def from_output(copies: Any) -> Mapping[str, Report]:
    """The newest reports in the output of all copies of the server."""
    reports: dict[str, Report] = {}
    for copy in copies if isinstance(copies, list) else ():
        text = copy.get("tail") if isinstance(copy, dict) else None
        for line in text.split("\n") if isinstance(text, str) else ():
            for name, one in _from_line(line).items():
                if name not in reports or (one.over, one.at) >= (reports[name].over, reports[name].at):
                    reports[name] = one
    return reports


def _from_line(line: str) -> Mapping[str, Report]:
    if not line.startswith(MARK):
        return NOTHING
    try:
        found = json.loads(line.removeprefix(MARK))
    except (ValueError, RecursionError):
        return NOTHING  # the output is cut at its beginning, for example
    if not isinstance(found, dict) or found.get("v") != 1 or not _is_time(found.get("at"), math.inf):
        return NOTHING
    return from_answer(found, float(found["at"]))


def _is_time(value: object, most: float) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return 0 <= value <= most and math.isfinite(value)
