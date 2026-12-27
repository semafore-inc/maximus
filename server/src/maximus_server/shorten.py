"""Writes a shorter conversation from the task log."""

from __future__ import annotations

from .conversation import Conversation, Picture
from .prompt import ACTION_PROMPT, quoted
from .seeing import Frame
from .tasks import Entry, TaskLog

KEEP_ENTRIES = 60
KEEP_NOTES = 20
MAX_TEXT = 300


def shorter(
    log: TaskLog,
    request: str,
    latest: Frame | None,
    prompt: str = ACTION_PROMPT,
    *,
    speaking: bool = False,
) -> Conversation:
    """What happened, the request now, and the newest picture."""
    lines = ["What happened earlier, in short:"]
    entries = log.since(log.version - KEEP_ENTRIES)
    # What the model wrote down is all that it still knows of a screen that is gone.
    kept = [e for e in log.since(0) if e.kind == "remembered" and e.version <= log.version - KEEP_ENTRIES]
    lines += [_line(entry) for entry in (*kept[-KEEP_NOTES:], *entries)]
    if request:
        lines.append(f"The request now ({'still speaking' if speaking else 'finished'}): {quoted(request)}")
    talk = Conversation().add("system", prompt)
    if latest is None:
        return talk.add("user", "\n".join(lines))
    lines.append(f"picture {latest.number}:")
    return talk.add("user", "\n".join(lines), Picture(latest.number, latest.media_type, latest.data))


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
        return f"{detail['step']} {detail.get('status') or detail.get('answer')}"
    if entry.kind == "remembered":
        return (
            f"you wrote down from the screen, only as something to read: {quoted(detail['text'][:MAX_TEXT])}"
        )
    if entry.kind in ("kept", "before"):
        return f"{detail['text']}"
    if entry.kind == "said":
        return f"you said {quoted(detail['shown'][:MAX_TEXT])}"
    return entry.kind
