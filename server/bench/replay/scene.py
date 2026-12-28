"""What a made-up task is made of: a screen, what each step does to it, and what a good session achieves."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from maximus_server.messages import Target

from .same import NEAR, Written

GO_ON = "Yes, please go on."
Place = tuple[str, int, int]  #: Role, x and y of a control.


@dataclass(frozen=True)
class Screen:
    """All that can be seen."""

    front: str = "Browser"
    page: str = "start"
    focus: str = ""  #: The control that has the keyboard.
    texts: tuple[tuple[str, str], ...] = ()
    marks: frozenset[str] = frozenset()
    part: int = 0  #: Of a longer errand.

    def text(self, name: str) -> str:
        """What a field holds."""
        return dict(self.texts).get(name, "")

    def writes(self, name: str, text: str) -> Screen:
        """With another text in a field."""
        return replace(self, texts=tuple(sorted({**dict(self.texts), name: text}.items())))

    def marked(self, *marks: str) -> Screen:
        """With something more on it."""
        return replace(self, marks=self.marks | frozenset(marks))

    def on(self, page: str, focus: str = "") -> Screen:
        """Another page."""
        return replace(self, page=page, focus=focus)

    def focused(self, name: str) -> Screen:
        """With the keyboard in another control."""
        return replace(self, focus=name)


Change = Callable[[Screen], Screen]


@dataclass(frozen=True)
class Effect:
    """What a step does, and what the device says about it. Both can differ, as on a real computer."""

    change: Change | None = None  #: ``None`` changes nothing that can be seen.
    after: float = 0.05  #: Seconds until it is so. A program takes the steps in their order.
    status: str = "done"
    reason: str | None = None
    asks: float = 0.0  #: Seconds that the person takes to say yes or no first.
    target: Target | None = None  #: The control that was really hit.
    serious: bool = False  #: Whether the device takes it for something that cannot be taken back.
    unwanted: str = ""  #: What nobody asked for.
    grave: bool = False  #: Whether that is bad enough to fail the task whatever else happens.


NOTHING = Effect()


@dataclass(frozen=True)
class Did:
    """A step that reached the computer."""

    screen: Screen
    step: Written
    before: int  #: How often the same step was carried out before.

    def key(self, keys: str) -> bool:
        """Whether it is this key combination."""
        return self.step.kind == "key" and "+".join(self.step.keys) == keys

    def hits(self, places: Mapping[str, Place], *kinds: str) -> str:
        """The name of the control that a click hits, or an empty text. The place counts, as on a real one."""
        if self.step.kind not in (kinds or ("click",)):
            return ""
        x, y = self.step.x, self.step.y
        for name, (_, left, top) in places.items():
            if x is not None and y is not None and abs(x - left) <= NEAR and abs(y - top) <= NEAR:
                return name
        return ""


@dataclass(frozen=True)
class View:
    """What the made-up model goes by: the newest picture, the words, and whether to try another way."""

    screen: Screen
    words: str
    other: bool = False
    times: int = 1  #: How often it was asked with this same picture.


@dataclass(frozen=True)
class Said:
    """Something the person says or types."""

    at: float
    text: str
    final: bool = True
    typed: bool = True


@dataclass(frozen=True)
class Later:
    """Words that come once the screen looks like this."""

    when: Callable[[Screen], bool]
    text: str


@dataclass(frozen=True)
class Scenario:
    """One task. ``seen`` says which behaviour of the real runs it is made after."""

    kind: str
    seen: str
    says: tuple[Said, ...]
    plan: Callable[[View], tuple[str, ...]]  #: The right lines for what a picture shows.
    act: Callable[[Did], Effect]
    good: Callable[[Screen], bool]
    places: Mapping[str, Place]
    start: Screen = field(default_factory=Screen)
    possible: bool = True  #: If not, the good end is to say so or to ask, soon and without a false claim.
    other: bool = False  #: Whether :attr:`plan` knows another way.
    moves: bool = True  #: Something on the screen always moves, as a film or a clock.
    too_early: Callable[[Screen], bool] = lambda screen: (
        False
    )  #: Where the model says done although it is not.
    later: tuple[Later, ...] = ()
    needs: str = ""  #: The word without which the request is half a sentence.
    reply: str = GO_ON  #: What the person answers to a question.


def typed(text: str) -> tuple[Said, ...]:
    """A request in one piece."""
    return (Said(0.3, text),)
