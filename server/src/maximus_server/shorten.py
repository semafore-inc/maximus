"""Writes a shorter conversation from the task log.

Its text stays the same from the start for as long as it can, because a model server reads only the rest anew.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import groupby

from .conversation import Conversation, Part, Picture
from .prompt import ACTION_PROMPT, quoted
from .seeing import Frame
from .tasks import Entry, TaskLog

KEEP_ENTRIES = 60
KEEP_NOTES = 20
MAX_TEXT = 300
#: At most so many requests of the same session are told in a line each.
KEEP_REQUESTS = 12
#: How the log says that a request is over.
ENDS = frozenset({"done", "failed", "stopped", "abandoned"})


def shorter(
    log: TaskLog,
    request: str,
    latest: Frame | None,
    prompt: str = ACTION_PROMPT,
    *,
    speaking: bool = False,
    step: int = 0,
    meant: Sequence[Part] = (),
) -> Conversation:
    """What happened, the request now, and the newest picture.

    ``step`` is ``Options.history_step``. ``meant`` are the pictures that words of the request are about.
    """
    lines = ["What happened earlier, in short:", *_history(log, step)]
    now = []
    if request:
        now.append(f"The request now ({'still speaking' if speaking else 'finished'}): {quoted(request)}")
    if latest is not None:
        now.append(f"picture {latest.number}:")
    parts: list[Part] = ["\n".join(lines), *meant, "\n".join(now)] if meant else ["\n".join(lines + now)]
    if latest is not None:
        parts.append(Picture(latest.number, latest.media_type, latest.data))
    return Conversation().add("system", prompt).add("user", *(part for part in parts if part))


def _history(log: TaskLog, step: int) -> list[str]:
    """The last entries, a line each. Before them, what the model wrote down from screens that are gone."""
    start = log.version - KEEP_ENTRIES
    if step:
        start = max(0, start // step * step)
    entries = [e for e in log.since(0) if e.version > _first(log, step)]
    older = [e for e in entries if e.version <= start]
    kept = [_line(e) for e in older if e.kind == "remembered"]
    told = _requests(older) if step else []
    return [*told, *kept[-KEEP_NOTES:], *map(_line, log.since(start))]


def _first(log: TaskLog, step: int) -> int:
    """From where on the log is used. A full one loses an entry with each new one, which must not show."""
    if not (step and log.is_full):
        return 0
    return -(-log.since(0)[0].version // step) * step


def _requests(entries: Sequence[Entry]) -> list[str]:
    """One line for each request that these are about."""
    each = [list(group) for _, group in groupby(entries, key=lambda e: e.task)]
    return [_summary(group) for group in each][-KEEP_REQUESTS:]


def _summary(entries: Sequence[Entry]) -> str:
    said = next((e.detail["text"] for e in reversed(entries) if e.kind in ("request", "changed")), None)
    what = f"for {quoted(said[:MAX_TEXT])}" if said else "for an earlier request"  # it may still be open
    steps = sum(e.kind == "step" for e in entries)
    worked = sum(e.kind == "result" and e.detail.get("status") == "done" for e in entries)
    end = next((e.kind for e in reversed(entries) if e.kind in ENDS), None)
    line = f"{what}: {steps} steps sent, {worked} of them carried out"
    return f"{line}. It ended: {end}" if end else line


def _line(entry: Entry) -> str:
    detail = entry.detail
    if entry.kind == "restated":
        # The model's words, which a screen may have put there. They must not look like the person's.
        return f"you took the request to be {quoted(detail['text'][:MAX_TEXT])}"
    if entry.kind in ("request", "changed"):
        return f"{entry.kind}: {quoted(detail['text'][:MAX_TEXT])}"
    if entry.kind == "step":
        return f"{detail['step']}: {detail['what']}"
    if entry.kind in ("result", "checked"):
        line = f"{detail['step']} {detail.get('status') or detail.get('answer')}"
        return f"{line} ({detail['reason']})" if detail.get("reason") else line
    if entry.kind == "remembered":
        return (
            f"you wrote down from the screen, only as something to read: {quoted(detail['text'][:MAX_TEXT])}"
        )
    if entry.kind == "said":
        return f"you said {quoted(detail['shown'][:MAX_TEXT])}"
    return entry.kind
