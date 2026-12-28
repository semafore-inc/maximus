"""Whether a step worked, as far as facts from the device settle it without a question to a model.

It says "confirmed" only of a change that this kind of step makes and that nothing else explains. It says
"did nothing" only of a menu that did not open and a view that did not move: the same step may go out again
after that, so it is never said of one that would be done twice (``effects.py``). Everything else is
"cannot tell", and the checking model is asked as before. What sends, buys, deletes, submits or confirms is
always asked about, whatever the facts say.

A list of controls can miss one that its app says nothing about, so a wrong "confirmed" is not impossible
where only a list speaks. It cannot end a request: the end is always checked with the pictures.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from .controls import Control
from .device_facts import Reading
from .effects import ADDS, OPENERS, Expects, expected
from .harmless import CONSEQUENTIAL, TURNS_BACK
from .messages import Action, Target
from .moved import may_hit
from .rules import KEYS, plain
from .tasks import Step, may_have_sent
from .trying import CLICKS, FIELDS
from .two_lists import (
    MENU_ITEMS,
    Listed,
    came,
    front_app,
    is_same_app,
    kind,
    on_line,
    opened_a_window,
    rows,
    shift,
)


class Local(StrEnum):
    """What the facts say of a step."""

    CONFIRMED = "yes"
    NOTHING = "no"
    CANNOT_TELL = "cannot tell"


@dataclass(frozen=True)
class Facts:
    """What is known about one step without looking at a picture."""

    before: Listed | None = None  #: The controls in the picture that the step was written from.
    after: Listed | None = None  #: Those in the newest picture since it ran that has a list.
    reading: Reading | None = None  #: What the device read right before and after it.
    next_focus: Target | None = None  #: What had the keyboard when the next text or key ran.
    alone: bool = False  #: No other step can be the reason for what is new in ``after``.
    calm: bool = False  #: Nothing moved between ``before`` and the moment when the step ran.
    still: bool = False  #: It had its time, and nothing is new but what moves by itself.


#: One click there chooses it, and only "on" is right after that. A second one does not turn it off.
_CHOSEN = frozenset({"radio button", "radio", "tab", "tab button"} | {"row", "outline row"})
_CHOSEN |= {"list item", "listitem", "tree item", "treeitem", "cell", "gridcell", "table cell"}
#: The names that some apps have in the menu bar, if it is not the whole one.
_SHORT_NAMES = {"google chrome": "chrome", "visual studio code": "code"}
_SHORT_NAMES |= {f"microsoft {name}": name for name in ("word", "excel", "powerpoint", "outlook")}
#: How a program calls something new before anybody has named it.
_NEW_NAMES = frozenset({"new", "untitled", "unnamed"})
#: Words on a button that adds something, besides what it adds.
_FILLERS = frozenset({"a", "an", "another", "one", "more", "to", "the", "item"})
#: The sign on a small button that takes out the line it is on. A word such as "Remove" is consequential.
_CROSSES = frozenset({"×", "✕", "✖", "x", "-", "−", "–"})


def judge(step: Step, facts: Facts) -> Local:
    """What the facts say. The caller asks :func:`is_consequential` first."""
    if step.status != "done" or step.action.draws or step.missed or step.astray:
        return Local.CANNOT_TELL
    expects = expected(step.action, _listed(step, facts.before), serious=False)
    if _is_read(step, expects, facts):
        return Local.CONFIRMED
    if not facts.alone or facts.after is None:
        return Local.CANNOT_TELL
    if step.action.kind == "open_app":
        return _said(_is_in_front(step.action.app or "", facts.after))
    if facts.before is None or not (_hit_what_was_meant(step) and is_same_app(facts.before, facts.after)):
        return Local.CANNOT_TELL
    if _shows_in_lists(step.action, expects, facts, facts.before, facts.after):
        return Local.CONFIRMED
    return Local.NOTHING if _came_to_nothing(expects, step.action, facts) else Local.CANNOT_TELL


def is_consequential(step: Step, controls: Listed | None) -> bool:
    """Whether a step may send, buy, delete, submit or confirm something, so that a model is always asked.

    The core knows the real control, but its "no" counts only for a key: what Return presses has no name
    here. The lists of words are those that also keep such a step from starting early.
    """
    action = step.action
    if step.serious:
        return True
    if action.keys is not None:
        return action.keys in KEYS or (step.serious is None and _presses(action))
    if action.kind == "type":
        return "\n" in (action.text or "") or "\r" in (action.text or "")
    if action.kind not in CLICKS:
        return False
    names = [one.label for one in may_hit(action, _listed(step, controls))]
    names += [action.target.label] if action.target is not None else []
    if step.serious is None and any((plain(name) or name.strip()) in _CROSSES for name in names):
        return True  # it may close something, or delete it for good, and nobody says which
    return may_have_sent(action, ()) or any(CONSEQUENTIAL & set(plain(name).split()) for name in names)


def _presses(action: Action) -> bool:
    """Return and space press whatever has the keyboard."""
    return action.keys is not None and action.keys[-1] in ("enter", "space")


def _said(is_so: bool) -> Local:
    return Local.CONFIRMED if is_so else Local.CANNOT_TELL


def _listed(step: Step, controls: Listed | None) -> Listed:
    """With the control that the step really hit, which counts more than what the model called it."""
    action, hit = step.action, step.found
    if hit is None or action.x is None or action.y is None:
        return controls or ()
    return (*(controls or ()), Control(hit.label, hit.role, action.x, action.y))


def _hit_what_was_meant(step: Step) -> bool:
    """Whether the device says that the real control has the name that the model meant.

    What another control did proves nothing. A scroll and a key have no name.
    """
    meant, hit = step.action.target, step.found
    if step.action.kind not in (*CLICKS, "type"):
        return True
    if hit is None:
        return False
    if meant is None or not hit.label.strip():
        return step.action.kind == "type"  # it went to what had the keyboard
    ours, real = (f" {plain(one.label) or one.label.strip()} " for one in (meant, hit))
    return bool(ours.strip()) and (ours in real or real in ours)


# ---- what the device read -------------------------------------------------------------------------


def _is_read(step: Step, expects: Expects, facts: Facts) -> bool:
    """Whether the device itself read the change. No other step can have come in between."""
    read = facts.reading or Reading()
    if step.action.kind == "open_app":
        return read.front is True
    if step.action.kind == "scroll":
        return read.scrolled is True
    if not _hit_what_was_meant(step):
        return False
    match expects:
        case Expects.TEXT:
            return read.text is not None and read.text[1] > read.text[0]
        case Expects.FOCUS:
            return read.focus_moved is True or _keyboard_moved(step, facts.next_focus)
        case Expects.MOVES:
            return read.focus_moved is True or read.changed is True
        case Expects.KEY:
            by_return = read.focus_moved is True and _presses(step.action)
            return by_return or read.changed is True
        case Expects.SWITCH | Expects.VIEW if step.action.kind == "click":
            return _is_turned(step, read)
    return False


def _keyboard_moved(step: Step, now: Target | None) -> bool:
    """Whether the next text or key went to where this step should have put the keyboard."""
    if now is None or step.found is None or not (now.label.strip() and step.found.label.strip()):
        return False
    is_same = (plain(now.label), now.role) == (plain(step.found.label), step.found.role)
    return is_same if step.action.kind == "click" else not is_same


def _is_turned(step: Step, read: Reading) -> bool:
    if read.state is None or step.found is None:
        return False
    was, now = read.state
    role = step.found.role
    if role in _CHOSEN:
        return was != "on" and now == "on"
    return role in TURNS_BACK and was != now


# ---- what the lists show --------------------------------------------------------------------------


def _shows_in_lists(action: Action, expects: Expects, facts: Facts, before: Listed, after: Listed) -> bool:
    """Whether ``after`` holds what this kind of step leads to, and ``before`` did not."""
    new, gone = came(before, after), came(after, before)
    match expects:
        case Expects.OPENS:
            return any(one.role in MENU_ITEMS for one in new)
        case Expects.MOVES:
            return action.kind == "scroll" and _is_scrolled(action, before, after)
        case Expects.COUNT:
            return facts.calm and not gone and _is_one_more(action, before, new)
        case Expects.CHANGE | Expects.VIEW if action.kind in CLICKS:
            if _label(action) in _CROSSES:
                return facts.calm and not new and _is_one_less(action, before, gone)
            return opened_a_window(new) or _is_gone(action, before, after)
    return False


def _came_to_nothing(expects: Expects, action: Action, facts: Facts) -> bool:
    """Whether a menu did not open or a view did not move. One more of either does no harm."""
    if not facts.still or facts.before is None or facts.after is None:
        return False
    shows_always = expects is Expects.OPENS or action.kind == "scroll"
    return shows_always and _places(facts.before) == _places(facts.after) and not _is_menu_open(facts.after)


def _is_menu_open(controls: Listed) -> bool:
    return any(one.role in MENU_ITEMS for one in controls)


def _places(controls: Listed) -> frozenset[Control]:
    return frozenset(controls)


def _is_in_front(app: str, controls: Listed) -> bool:
    asked = plain(app)
    return bool(asked) and front_app(controls) in (asked, _SHORT_NAMES.get(asked, asked))


def _is_scrolled(action: Action, before: Listed, after: Listed) -> bool:
    """Whether the controls moved together, and against the way that was asked for.

    A banner at the top pushes a page down like a scroll up does. So nothing may have come up above it.
    """
    way = shift(before, after)
    if way is None:
        return False
    wanted = (action.dx or 0, action.dy or 0)
    if any(moved * asked > 0 or (moved and not asked) for moved, asked in zip(way, wanted, strict=True)):
        return False
    return way[1] <= 0 or not came(before, after)


def _is_one_more(action: Action, before: Listed, new: Listed) -> bool:
    """Whether exactly one row came, with all that is new on its line, and it is named like a new one."""
    added = rows(new)
    if len(added) != 1 or not _belong_to(added[0].y, new, before):
        return False
    name, others = set(plain(added[0].label).split()), rows(before)
    if not name:  # among rows without names, nobody could tell it from one that came by itself
        return bool(others) and all(one.label.strip() for one in others)
    thing = set(_label(action).split()) - ADDS - _FILLERS
    return bool(name & (thing | _NEW_NAMES))


def _is_one_less(action: Action, before: Listed, gone: Listed) -> bool:
    """Whether one row went, and it was on the line of the cross that was clicked."""
    taken, y = rows(gone), action.y or 0
    return len(taken) == 1 and on_line(taken[0], y) and _belong_to(y, gone, before)


def _belong_to(y: int, some: Listed, before: Listed) -> bool:
    """Whether these are the parts of one row: on its line, or one more or less of what each row has.

    Nobody can tell which "Remove" of several is the new one, because the others move with their rows.
    """
    often, had = Counter(map(kind, some)), Counter(map(kind, before))
    return all(on_line(one, y) or (often[kind(one)] == 1 and had[kind(one)] > 1) for one in some)


def _is_gone(action: Action, before: Listed, after: Listed) -> bool:
    """Whether the control that was clicked is there no more. A menu closes whatever its item did."""
    hit = {kind(one) for one in may_hit(action, before) if plain(one.label) == _label(action)}
    if not hit or any(role in MENU_ITEMS | OPENERS | FIELDS for _, role in hit):
        return False
    return not hit & {kind(one) for one in after}


def _label(action: Action) -> str:
    label = action.target.label if action.target is not None else ""
    return plain(label) or label.strip()
