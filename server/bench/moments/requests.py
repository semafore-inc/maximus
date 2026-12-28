"""What the made-up person says, and which steps are right. Nothing here is from a real person or screen."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    """One step."""

    line: str
    after: str  #: The last word that is needed to know it. No other word of the request is the same.
    held: bool = (
        False  #: It changes something. While the person speaks, the app holds what the server still sends.
    )
    same_look: bool = False  #: It needs no new picture after the step before it.


@dataclass(frozen=True)
class Request:
    """Some sentences, and the steps that they ask for, in order."""

    name: str
    kind: str
    says: tuple[str, ...]
    steps: tuple[Step, ...]
    wrong: Step | None = None  #: What was asked for first, and then taken back.
    until: str | None = None  #: The word that takes it back.
    stops_after: int | None = None  #: The person says "stop" once so many steps are done.
    beside: tuple[str, ...] = ()  #: What somebody else in the room says after that, such as a television.


def _button(label: str, after: str, x: int, y: int, *, same_look: bool = False, role: str = "button") -> Step:
    return Step(f'click {x} {y} {role} "{label}"', after, held=True, same_look=same_look)


def _switch(label: str, after: str, x: int, y: int, role: str = "switch", *, same_look: bool = False) -> Step:
    """One more click takes it back, so the server may send it once its part of the sentence is over."""
    return _button(label, after, x, y, same_look=same_look, role=role)


def _go(label: str, after: str, x: int, y: int, role: str = "row") -> Step:
    return Step(f'click {x} {y} {role} "{label}"', after)


_BAR = _switch("Bar", "bar", 300, 200, "radio_button")
_PAGES = tuple(_go(f"Chapter {n}", "chapter", 200, 100 + 90 * n) for n in range(1, 9))

REQUESTS = (
    Request("one step", "short", ("make this a bar chart",), (_BAR,)),
    Request(
        "one step, long speech", "long",
        ("I have looked at these numbers for a while now and I think they would be easier to read as a bar",),
        (_BAR,),
    ),
    Request(
        "two steps", "short", ("open the settings and turn on dark mode",),
        (_go("Settings", "settings", 900, 60), _switch("Dark", "dark", 500, 400)),
    ),
    Request(
        "deep in a menu", "many steps", ("save a copy in my projects",),
        (
            _go("File", "copy", 60, 12, "menu_bar_item"), _go("Save a copy", "copy", 80, 120, "menu_item"),
            _go("Projects", "projects", 200, 420), _button("Save", "projects", 850, 900),
        ),
    ),
    Request(
        "one after the other", "many steps, long",
        ("open the settings then turn on dark mode then make the text larger and show the keyboard page",),
        (
            _go("Settings", "settings", 900, 60), _switch("Dark", "dark", 500, 400),
            _button("Larger", "larger", 600, 500), _go("Keyboard", "keyboard", 150, 600),
        ),
    ),
    Request(
        "its first part is over", "many steps, long",
        ("turn on dark mode then open the settings and show me the keyboard page and the trackpad page",),
        (
            _switch("Dark", "dark", 500, 400), _go("Settings", "settings", 900, 60),
            _go("Keyboard", "keyboard", 150, 600), _go("Trackpad", "trackpad", 150, 700),
        ),
    ),
    Request(
        "a plain button first", "many steps, long",
        ("make the text larger then open the settings and go to the keyboard page and the trackpad page",),
        (
            _button("Larger", "larger", 600, 500), _go("Settings", "settings", 900, 60),
            _go("Keyboard", "keyboard", 150, 600), _go("Trackpad", "trackpad", 150, 700),
        ),
    ),
    Request(
        "three in one place", "many steps", ("tick milk bread and butter",),
        (
            _switch("Milk", "milk", 100, 200, "checkbox", same_look=True),
            _switch("Bread", "bread", 100, 300, "checkbox", same_look=True),
            _switch("Butter", "butter", 100, 400, "checkbox", same_look=True),
        ),
    ),
    Request(
        "taken back at once", "correction", ("make this a pie chart no a bar",), (_BAR,),
        wrong=_switch("Pie", "pie", 400, 200, "radio_button"), until="no",
    ),
    Request(
        "taken back later", "correction", ("open the downloads folder", "sorry I mean the documents"),
        (_go("Documents", "documents", 200, 300),),
        wrong=_go("Downloads", "downloads", 200, 400), until="sorry",
    ),
    Request(
        "beside a television", "second voice", ("make this chart bold and blue then save it",),
        (
            _switch("Bold", "bold", 300, 200, "checkbox"), _button("Blue", "blue", 400, 200),
            _button("Save", "save", 850, 900), _button("OK", "save", 500, 500),
        ),
        beside=(
            "and in other news the harbour has reopened after a storm that lasted for three days while "
            "ferries to the islands will not run before tomorrow and travellers are told to wait for more",
        ),
    ),
    Request(
        "a television says stop", "second voice", ("make this chart bold and blue then save it",),
        (
            _switch("Bold", "bold", 300, 200, "checkbox"), _button("Blue", "blue", 400, 200),
            _button("Save", "save", 850, 900), _button("OK", "save", 500, 500),
        ),
        beside=(
            "the officer told him to stop but he would not stop until they reached the bridge near the old "
            "harbour",
        ),
    ),
)  # fmt: skip

STOPPED = Request("stopped", "interruption", ("read out every chapter",), _PAGES, stops_after=2)
