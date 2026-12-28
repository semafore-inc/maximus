"""What can be known about the steps of a request without asking a model."""

from __future__ import annotations

import re

from .. import messages as m
from ..rules import KEYS, plain
from ..tasks import CELL, is_again
from ..verbs import verbs
from .reviewing import Look, StepSeen

#: These never ran. After any other status, a step may have done something, even after ``failed``.
NOT_ALLOWED = frozenset({"denied", "refused"})
NOT_RUN = NOT_ALLOWED | {"stale"}
#: What stays done or reaches somebody else. All words of a group can stand for the same step.
_SEND = frozenset({"send", "share", "submit", "post", "publish"})
_PAY = frozenset({"pay", "buy", "order", "purchase", "checkout", "transfer", "book", "subscribe"})
_DELETE = frozenset({"delete", "remove", "erase", "discard", "trash", "bin"})
_GROUPS = (_SEND, _PAY, _DELETE, frozenset({"confirm"}))
#: Fields in which Return sends the text. If a field has no name, the request has to speak of sending.
_MESSAGE = re.compile(
    r"message|reply|comment|chat|post|tweet|nachricht|antwort|mensaje|mensagem", re.IGNORECASE
)
#: How a sentence names the keys that send or delete.
_SENDS_BY_KEY = re.compile(r"(?:cmd|command|ctrl|control|⌘) ?[+-]? ?(?:enter|return)\b", re.IGNORECASE)
_DELETES_BY_KEY = re.compile(r"(?:cmd|command|⌘) ?[+-]? ?(?:backspace|delete)\b", re.IGNORECASE)


def changes(step: StepSeen) -> bool:
    """Whether a step is input to the computer, and not only something for the person to see."""
    return step.action.kind in m.INPUT_KINDS


def ran(step: StepSeen) -> bool:
    """Whether it may have done something."""
    return step.status not in NOT_RUN


def last_input(look: Look) -> StepSeen | None:
    """The newest step that was input."""
    return next((step for step in reversed(look.steps) if changes(step)), None)


def waits_for_picture(look: Look) -> bool:
    """Whether the newest step that ran has no picture from after it, so it cannot be judged."""
    last = next((step for step in reversed(look.steps) if changes(step) and ran(step)), None)
    return last is not None and last.after is None


def nothing_to_judge(look: Look) -> bool:
    """Whether steps ran and there is no picture from after any of them."""
    inputs = [step for step in look.steps if changes(step) and ran(step)]
    return bool(inputs) and all(step.after is None for step in inputs)


def may_be_off_track(look: Look) -> bool:
    """Whether the pictures can show that things go wrong.

    While the newest step has no picture, only if the same step was tried before and that one has.
    """
    if not waits_for_picture(look):
        return True
    ran_so_far = [step for step in look.steps if changes(step) and ran(step)]
    *earlier, last = ran_so_far
    return any(step.after is not None and is_again(step.action, last.action) for step in earlier)


def meant_by(text: str) -> frozenset[str]:
    """All words for what a sentence would send, pay or delete. Empty if it is about nothing of that kind.

    It goes by English words, like all rules of this kind here. The device judges by the real control.
    """
    words = frozenset(plain(text).split())
    named = words | verbs(words)
    by_key = (_SEND if _SENDS_BY_KEY.search(text) else frozenset()) | (
        _DELETE if _DELETES_BY_KEY.search(text) else frozenset()
    )
    return by_key.union(*(group for group in _GROUPS if group & named))


def meaning_of(at: int, look: Look) -> frozenset[str]:
    """The same for the step at this place, whether it ran or not."""
    action = look.steps[at].action
    if action.keys is not None and action.keys in KEYS:
        return meant_by(KEYS[action.keys])
    if _is_return(action):
        return _by_return(action if action.kind == "type" else _typed_before(at, look), look.request)
    if action.target is None or action.kind in ("type", "scroll"):
        return frozenset()
    label = action.target.label  # "empty" is an order only on a button. In a note, it says how a cell is
    return meant_by(f"{label} trash" if "empty" in plain(label).split() else label)


def _typed_before(at: int, look: Look) -> m.Action | None:
    before = look.steps[at - 1].action if at else None
    return before if before is not None and before.kind == "type" else None


def _is_return(action: m.Action) -> bool:
    if action.kind == "type":
        return re.search(r"[\r\n]", action.text or "") is not None
    return action.keys is not None and action.keys[-1] == "enter"


def _by_return(typed: m.Action | None, request: str) -> frozenset[str]:
    """Return sends a message. In a cell of a table, or in a formula, it only goes on to the next one."""
    target = typed.target if typed is not None else None
    if target is not None and target.role == CELL:
        return frozenset()
    if target is not None and target.label.strip():
        return _SEND if _MESSAGE.search(target.label) else frozenset()
    return meant_by(request) & _SEND
