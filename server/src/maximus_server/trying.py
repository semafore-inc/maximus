"""What is known about the steps that were tried: which ones wore out, what they hit, and how far it got."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence

from .messages import Action, Target
from .prompt import quoted
from .rules import plain
from .tasks import TABS, Step, could_not, describe, is_again, near, opens, told

#: How often a step may fail at the same place, or run without a sign of it, before another way is needed.
TRIES = 2
#: A click at another place is no repetition, but after this many the person is asked.
AIMS = 4
#: So far apart are two places that a model writes for the same point.
JITTER = 8
CLICKS = ("click", "double_click", "right_click")
#: What the model is told of any step that nothing shows of. It knows best what the step may have done.
MAY_BE_OUT = "If it may have sent, paid, saved or copied something, do not do that again in any way."
#: A name on the screen can be a whole message.
MOST_OF_A_NAME = 80
#: The roles of a control for text. The core has the same ones, and "field" is what the model writes.
FIELDS = frozenset(
    {"field", "text field", "textfield", "textbox", "text box", "text input", "combo box", "combobox"}
    | {"text area", "textarea", "text view", "search field", "searchbox", "search box"}
)
#: Keys that only change a text. Without a text field, they do nothing or something else.
_EDITS = frozenset({"delete", "backspace"}) | {("cmd", key) for key in "avxz"}


def _name(text: str) -> str:
    """A name from the screen: quoted, on one line, and not too long, so that it is only something to read."""
    short = " ".join(text.split())
    return quoted(short if len(short) <= MOST_OF_A_NAME else f"{short[:MOST_OF_A_NAME]}…")


def _control(target: Target) -> str:
    return f"{_name(target.label)}, and its role is {_name(target.role)}"


def aims_anew(action: Action, step: Step) -> bool:
    """Whether this is a click on the same thing as before, but at another place."""
    before = step.action
    if action.kind != before.kind or action.kind not in CLICKS or action.x is None or before.x is None:
        return False
    away = max(abs(action.x - before.x), abs((action.y or 0) - (before.y or 0)))
    return step.status == "done" and away > JITTER


def is_something_else(action: Action, step: Step) -> bool:
    """Whether the device has said of this place that another control is there, or one without a name.

    A name that is part of the real one, or holds it, may fit. The device decides about that, but only once.
    """
    named, there = action.target, step.found
    if step.status != "stale" or there is None or named is None:
        return False
    if action.x is None or step.action.x is None or not near(step.action, action):
        return False
    if named == step.action.target:
        return True
    ours, real = plain(named.label), plain(there.label)
    return not (ours and real and (ours in real or real in ours))


def is_still_there(found: Target) -> str:
    """For the model, about a step that did not go out because something else is at its place."""
    if not found.label.strip():
        return "the control at that place has no name, and the screen has not changed there. Choose"
    return (
        f"the control at that place is still called {_control(found)}. If you mean that control, use "
        "exactly this name. Otherwise choose"
    )


def what_ran(action: Action, ran: Action | None = None) -> str:
    """For the model, about a step that is left out because of one that ``ran`` at the same place."""
    if ran is None or is_again(ran, action) or ran.target == action.target:
        return f"not sent again: {describe(action)} is done"
    return f"not sent yet: {describe(action)}. What ran at the same place is {describe(ran)}"


def only_fills_in(step: Step) -> bool:
    """Whether a step only fills in a form: it types, edits, or goes to a field."""
    action = step.action
    if action.kind in ("click", "double_click"):
        roles = {
            one.role.strip().lower().replace("_", " ")
            for one in (action.target, step.found)
            if one is not None
        }
        return bool(roles & FIELDS)
    return action.keys in TABS or needs_a_field(action)


def needs_a_field(action: Action) -> bool:
    """Whether a step does nothing without a text field, as far as its kind can tell."""
    if action.keys is not None:
        return action.keys in _EDITS or (len(action.keys) == 1 and action.keys[0] in _EDITS)
    return action.kind == "type"


#: What the core calls the things that take no text.
_TAKES_NO_TEXT = frozenset(
    {"button", "link", "check box", "checkbox", "radio button", "radio", "switch", "toggle"}
    | {"close button", "minimize button", "zoom button", "full screen button"}
)


def is_text_for_a_button(step: Step) -> bool:
    """Whether the device did not type, because what has the keyboard takes no text."""
    return step.action.kind == "type" and step.found is not None and step.found.role in _TAKES_NO_TEXT


def what_was_there(step: Step) -> str:
    """For the model, about a step that did nothing because its control was not there."""
    if step.found is None:
        return ""
    if is_text_for_a_button(step):
        has_a_name = bool(step.found.label.strip())
        named = _control(step.found) if has_a_name else f"a {step.found.role} without a name"
        return (
            f". It is {named}. Click the field first and look whether it has the keyboard. If this is the "
            "field all the same, type once more"
        )
    if not step.found.label.strip():
        return ". There is no control with a name there. Take the right one from the list of controls"
    meant = f", not {_name(step.action.target.label)}" if step.action.target is not None else ""
    return (
        f". What is there is called {_control(step.found)}{meant}. If you mean that control, write the step "
        "again with exactly this name"
    )


def what_it_hit(step: Step) -> str:
    """For the model, about a step that ran: whether it may have hit something else than was meant."""
    if step.missed:
        if step.action.keys is not None:
            return ", but no text field had the keyboard, so it changed no text. Click the field first"
        return (
            ", but no text field had the keyboard. If the text was for a field, click that field first, "
            "look, and type it again"
        )
    if step.astray:
        return (
            ", but nobody knows whether that was the right field. Look in the picture where the text is "
            "before you go on"
        )
    meant, hit = step.action.target, step.found
    if meant is None or hit is None or plain(hit.label) == plain(meant.label):
        return ""
    if not hit.label.strip():
        return ", but what it hit has no name. Look whether it did what you wanted"
    return f". What it hit is called {_control(hit)}. Look whether that is what you wanted"


#: Why the device did not press a key: the text before it may be in a wrong field, and nobody has looked yet.
FIELD_UNKNOWN = "field_unknown"
#: Why it did not click: the spot looks different from the picture that the click was meant for.
SCREEN_MOVED = "screen_moved"


def _led_nowhere(step: Step) -> bool:
    turned_down = step.status in ("stale", "failed") and not step.put_off
    return turned_down or step.missed or step.idle or step.verdict == "no"


def misses_in_a_row(steps: Iterable[Step], worked: Collection[str], again: Collection[str] = ()) -> int:
    """How many answers in a row, up to now, had only steps that missed, whatever the reason.

    A step that nobody knows about yet says nothing. Nor does one that only left the screen as it was: so do
    "Copy link" and "Mute". It missed if the model wanted it ``again``. One that ``worked`` ends the row.
    """
    answers: set[int] = set()
    for step in sorted(steps, key=lambda s: s.ended, reverse=True):
        if step.idle and step.verdict != "no" and step.id not in again:
            continue
        if _led_nowhere(step):
            answers.add(step.answer)
        elif step.status == "done" and step.id in worked:
            break
    return len(answers)


def brought_something(steps: Iterable[Step], worked: Collection[str]) -> bool:
    """Whether one of these steps did something that shows."""
    return any(s.status == "done" and s.id in worked and not _led_nowhere(s) for s in steps)


def is_worn_out(action: Action, steps: Iterable[Step], since: float) -> bool:
    """Whether this step led nowhere so often that only another way makes sense.

    Another step that opened something in between may have made room for it.
    """
    tries = 0
    for step in steps:
        again = is_again(step.action, action)
        if step.sent < since or (again and not _led_nowhere(step)):
            continue
        if again:
            tries += action.x is None or step.action.x is None or near(step.action, action)
        elif step.status == "done" and not _led_nowhere(step) and opens(step.action):
            tries = 0
    return tries >= TRIES


def what_failed(steps: Sequence[Step]) -> str:
    """The last steps that led nowhere, for the model, each only once."""
    lines: dict[str, None] = {}
    for step in steps:
        if _led_nowhere(step):
            there = (
                f" (there was {_name(step.found.label)})" if step.found and step.found.label.strip() else ""
            )
            lines[f"{describe(step.action)}{there}"] = None
    return "; ".join([*lines][-5:])


def so_far(steps: Sequence[Step]) -> str:
    """What was done, for the person, to go after "I". Empty if nothing was."""
    done: dict[str, None] = {}
    for step in steps:
        if step.status == "done" and not _led_nowhere(step) and step.action.kind not in ("key", "scroll"):
            done[told(step.action)] = None
    last = [*done][-3:]
    return last[0] if len(last) == 1 else " and ".join(filter(None, (", ".join(last[:-1]), *last[-1:])))


def how_far(steps: Sequence[Step], failed: Action, where: str) -> str:
    """One sentence for the end: how far it got, and what was in the way."""
    others = [s for s in steps if not is_again(s.action, failed)]
    return but_first(others, f"could not {could_not(failed)}{where}.")


def but_first(steps: Sequence[Step], problem: str) -> str:
    """What was done, and then the ``problem``, which goes after "I"."""
    did = so_far(steps)
    return f"I {did}, but I {problem}" if did else f"I {problem}"
