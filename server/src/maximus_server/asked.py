"""Whether the device asked the person before a step, and about what kind of thing. Only for the log.

The device does not say why it asked. This is as much as its result shows, in words from this file only.
A question that led to no such result is missing, and nothing may be decided by it.
"""

from __future__ import annotations

from dataclasses import replace

from .rules import needs_finished_speech
from .tasks import Step

#: What a step is about if no control says it.
BY_KIND = {"key": "a key", "open_app": "an app", "type": "a text", "drag": "a drag"}


def was_asked(step: Step, reason: str | None) -> str:
    """The end of a line about this step. It is empty if nobody was asked, or if the device does not tell.

    A serious step never runs without a yes, but for a message that the server says was asked for. The device does not
    tell whether it asked about that one.
    """
    if reason == "person_said_no":
        return f", asked: no ({_about(step)})"
    if step.requested and step.serious:
        return ", asked: not known (a message they wanted sent)"
    return f", asked: yes ({_about(step)})" if step.serious else ""


def _about(step: Step) -> str:
    action, found = step.action, step.found
    if action.kind in BY_KIND:
        return BY_KIND[action.kind]
    if found is not None and not any(map(str.isalnum, found.label)):
        return "no readable name"
    names = (action, action if found is None else replace(action, target=found))
    # Else it was the app, a window that was not read to its end, or a name that only the device takes
    # as serious.
    return "a serious name" if any(map(needs_finished_speech, names)) else "something else"
