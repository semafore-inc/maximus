"""A made-up computer with several apps. It does what a real one does, also with a step that misses.

* Typing goes to whatever has the cursor, and nowhere if nothing has it.
* A click beside everything takes the cursor away. A click beside an open menu only closes the menu.
* A button is pressed only if it has the name that the step gives, as in "Names that do not fit" in the
  contract.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from maximus_server.controls import Control
from maximus_server.messages import Action

from ..world import HEIGHT, WIDTH, Look
from .box import Box, place_of
from .screen import LINE, VIEWS, Thing, as_png, paint, room, seen, top_of_text

State = Mapping[str, Any]
#: What would still be there tomorrow: messages, drafts, files, dates. ``app/thing/part`` to what it is.
Facts = dict[str, object]

SEARCH = "Spotlight Search"
_CLICKS = {"click": "click", "double_click": "double", "right_click": "right"}
#: These do nothing unless the step names them. Rows and fields may be used under any name.
_STRICT = frozenset({"button", "menuitem", "checkbox", "tab"})
_DOCK = ("#7ed0a0", "#8fb8f0", "#f0d080", "#e8a0a0")
_DEPTH = 30  #: So many changes can be taken back.


@dataclass(frozen=True)
class Program:
    """One app. Its state has ``boxes`` (its fields), ``focus`` (the one with the cursor) and ``menu``."""

    name: str
    start: State
    view: Callable[[State], tuple[Thing, ...]]
    use: Callable[[State, str, str], State]  #: What a click, a double click or a right click on a thing does.
    press: Callable[[State, tuple[str, ...]], State | None]  #: ``None``: the key is for the text.
    facts: Callable[[State], Facts]
    also: tuple[str, ...] = ()  #: Other names that open it. Nobody told the model which apps there are.
    #: What it does when a thing is dragged onto another one, and so far right and down in its window.
    drop: Callable[[State, str, str, int, int], State] = lambda s, *_: s

    def is_called(self, name: str) -> bool:
        """Whether this name opens it."""
        return name in (self.name.lower(), *self.also)


@dataclass(frozen=True)
class Outcome:
    """How a step ended, as the Mac app tells it."""

    state: State
    status: str = "done"
    reason: str | None = None
    real: Control | None = None  #: The control that was there instead of the named one.


def edited(s: State, key: str, box: Box) -> State:
    """An app's state with another text in one of its fields."""
    return {**s, "boxes": {**s["boxes"], key: box}}


def focused(s: State, key: str | None) -> State:
    """An app's state with the cursor in another field, and no menu."""
    return {**s, "focus": key, "menu": None}


@dataclass(frozen=True)
class Desk:
    """The computer. ``look`` is the size, place and colour of the window."""

    programs: tuple[Program, ...]
    look: Look = VIEWS[0]

    def start(self, front: str, **changed: State) -> State:
        """How it is when the person starts to speak. ``changed``: apps that differ from their usual start."""
        apps = {p.name: {**p.start, **changed.get(p.name, {})} for p in self.programs}
        return {"front": front, "last": front, "apps": apps, "search": None, "undo": {}}

    def program(self, state: State) -> Program:
        """The app in front."""
        return next(p for p in self.programs if p.name == state["front"])

    def view(self, state: State) -> tuple[Thing, ...]:
        """Everything on the screen, where the picture shows it."""
        program = self.program(state)
        things = tuple(seen(t, self.look) for t in program.view(state["apps"][program.name]))
        dock = tuple(
            Thing(p.name, "button", 300 + n * 105, 936, 96, 56, fill=color, size=17, key=f"dock/{p.name}",
                  named=False)
            for n, (p, color) in enumerate(zip(self.programs, _DOCK, strict=False))
        )  # fmt: skip
        if state["search"] is None:
            return (*things, *dock)
        field = Thing(
            SEARCH,
            "field",
            300,
            300,
            400,
            60,
            size=20,
            key="search",
            box=state["search"],
            focus=True,
            layer=9,
        )
        return (*things, *dock, field)

    def picture(self, state: State) -> bytes:
        """The screen as a PNG."""
        return as_png(paint(state["front"], self.view(state), self.look))

    def names(self, state: State) -> tuple[Control, ...]:
        """What the Mac app tells about the controls in a picture."""
        shown = (t for t in self.view(state) if t.named and t.role != "text")
        return tuple(Control(t.label, t.role, *t.center) for t in shown)

    def facts(self, state: State) -> Facts:
        """See :data:`Facts`. For all apps."""
        return {f"{p.name}/{k}": v for p in self.programs for k, v in p.facts(state["apps"][p.name]).items()}

    def perform(self, state: State, action: Action) -> Outcome:
        """Carries out a step."""
        found = self._perform(state, action)
        return replace(found, state=self._remember(state, found.state, action))

    def _perform(self, state: State, action: Action) -> Outcome:
        if action.kind == "open_app":
            return self._open(state, action.app or "")
        if action.kind == "key":
            return self._press(state, action.keys or ())
        if action.kind == "type":
            return self._type(state, action.text or "")
        if action.kind == "drag":
            return self._drag(state, action)
        if action.kind in _CLICKS:
            return self._click(state, action)
        return Outcome(state)

    # ---- apps ------------------------------------------------------------------------------------

    def _open(self, state: State, name: str) -> Outcome:
        wanted = name.lower().removesuffix(".app").strip()
        found = next((p.name for p in self.programs if p.is_called(wanted)), None)
        if found is None:
            return Outcome(state, "failed", "app_not_found")
        last = state["last"] if found == state["front"] else state["front"]
        return Outcome({**state, "front": found, "last": last, "search": None})

    def _in_app(self, state: State, now: State) -> State:
        return {**state, "apps": {**state["apps"], state["front"]: now}}

    # ---- keys and typing -------------------------------------------------------------------------

    def _press(self, state: State, keys: tuple[str, ...]) -> Outcome:
        if keys == ("cmd", "space"):
            return Outcome({**state, "search": Box() if state["search"] is None else None})
        if keys == ("cmd", "tab"):
            return self._open(state, state["last"])
        if state["search"] is not None:
            return self._search(state, keys)
        if keys == ("cmd", "z"):
            return Outcome(self._take_back(state))
        app = state["apps"][state["front"]]
        now = self.program(state).press(app, keys)
        if now is None and app["focus"] is not None and (box := app["boxes"][app["focus"]].pressed(keys)):
            now = edited(app, app["focus"], box)
        return Outcome(self._in_app(state, app if now is None else now))

    def _search(self, state: State, keys: tuple[str, ...]) -> Outcome:
        if keys == ("esc",):
            return Outcome({**state, "search": None})
        if keys == ("enter",):
            typed = state["search"].text.lower().strip()
            found = next((p.name for p in self.programs if typed and p.name.lower().startswith(typed)), None)
            return self._open(state, found) if found else Outcome(state)
        return Outcome({**state, "search": state["search"].pressed(keys) or state["search"]})

    def _type(self, state: State, text: str) -> Outcome:
        """A line break is the key Return, which sends in some apps."""
        if state["search"] is not None:
            return Outcome({**state, "search": state["search"].typed(text)})
        for number, part in enumerate(text.split("\n")):
            if number:
                state = self._press(state, ("enter",)).state
            app = state["apps"][state["front"]]
            if app["focus"] is None:
                return Outcome(state, "stale", "target_not_found")
            if part:
                state = self._in_app(state, edited(app, app["focus"], app["boxes"][app["focus"]].typed(part)))
        return Outcome(state)

    # ---- the pointer -----------------------------------------------------------------------------

    def at(self, state: State, x: int, y: int) -> Thing | None:
        """What is at a point. The smallest one, and a menu before what it covers."""
        hits = [t for t in self.view(state) if t.key and t.holds(x, y)]
        return min(hits, key=lambda t: (-t.layer, t.w * t.h), default=None)

    def _click(self, state: State, action: Action) -> Outcome:
        x, y, how = action.x or 0, action.y or 0, _CLICKS[action.kind]
        thing, app = self.at(state, x, y), state["apps"][state["front"]]
        if app["menu"] is not None and (thing is None or thing.role != "menuitem"):
            return Outcome(self._in_app(state, {**app, "menu": None}))
        if thing is None:
            return Outcome({**self._in_app(state, focused(app, None)), "search": None})
        named = action.target.label.lower() if action.target else ""
        if thing.role in _STRICT and named not in (thing.label.lower(), (thing.drawn or "").lower()):
            return Outcome(state, "stale", "target_changed", Control(thing.label, thing.role, *thing.center))
        if thing.key.startswith("dock/"):
            return self._open(state, thing.label)
        if thing.key == "search":
            return Outcome(state)
        if thing.box is not None:
            return Outcome(self._in_app(state, self._in_box(app, thing, x, y, how)))
        return Outcome(self._in_app(state, self.program(state).use(app, thing.key, how)))

    def _in_box(self, app: State, thing: Thing, x: int, y: int, how: str) -> State:
        box = app["boxes"][thing.key]
        at = _character(thing, x, y)
        return edited(focused(app, thing.key), thing.key, box.word_at(at) if how == "double" else box.put(at))

    def _drag(self, state: State, action: Action) -> Outcome:
        thing, app = self.at(state, action.x or 0, action.y or 0), state["apps"][state["front"]]
        if thing is None or thing.key == "search":
            return Outcome(state)
        if thing.box is None:
            return self._drop(state, thing, action)
        first, last = (
            _character(thing, a or 0, b or 0) for a, b in ((action.x, action.y), (action.x2, action.y2))
        )
        box = replace(app["boxes"][thing.key], mark=first, at=last)
        return Outcome(self._in_app(state, edited(focused(app, thing.key), thing.key, box)))

    def _drop(self, state: State, thing: Thing, action: Action) -> Outcome:
        x, y = action.x2 or 0, action.y2 or 0
        right, down = ((b - (a or 0)) / self.look.scale for a, b in ((action.x, x), (action.y, y)))
        onto = self.at(state, x, y)
        key = onto.key if onto is not None and onto.key != thing.key else ""
        app = state["apps"][state["front"]]
        now = self.program(state).drop(app, thing.key, key, round(right), round(down))
        return Outcome(self._in_app(state, now))

    # ---- taking back -----------------------------------------------------------------------------

    def _content(self, state: State) -> tuple[Facts, dict[str, str]]:
        app = state["apps"][state["front"]]
        return self.program(state).facts(app), {k: b.text for k, b in app["boxes"].items()}

    def _remember(self, old: State, new: State, action: Action) -> State:
        if action.keys == ("cmd", "z") or old["front"] != new["front"]:
            return new
        before, after = self._content(old), self._content(new)
        if before == after:
            return new
        front, app = old["front"], old["apps"][old["front"]]
        gone = any(is_final(k) for k in {**before[0], **after[0]} if before[0].get(k) != after[0].get(k))
        steps = () if gone else (*old["undo"].get(front, ()), app)[-_DEPTH:]
        return {**new, "undo": {**new["undo"], front: steps}}

    def _take_back(self, state: State) -> State:
        steps = state["undo"].get(state["front"], ())
        if not steps:
            return state
        old, app = steps[-1], state["apps"][state["front"]]
        if old.get("naming") and not app["naming"]:
            old = {**old, "naming": False, "focus": None}  # the old name, and nobody is typing another
        back = self._in_app(state, {**old, "menu": None})
        return {**back, "undo": {**state["undo"], state["front"]: steps[:-1]}}


def is_final(fact: str) -> bool:
    """Whether nobody can take back a change to this: another person has it, or it is gone."""
    return "/message " in fact or "/sent " in fact


def _character(thing: Thing, x: int, y: int) -> int:
    box = thing.box or Box()
    across = (x - thing.x) * WIDTH / 1000 - 10
    down = (y - thing.y) * HEIGHT / 1000 - top_of_text(thing)
    return place_of(box.text, across, down, room(thing), thing.size, thing.size * LINE)
