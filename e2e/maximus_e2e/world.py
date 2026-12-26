"""What a made-up desktop has to offer to the simulated Mac. :mod:`desktop` and :mod:`hosted.screens` do."""

from __future__ import annotations

from typing import Any, Protocol

from bench.world import State

from .desktop import Control


class World(Protocol):
    """A made-up desktop. A module can be one."""

    @property
    def CONSEQUENTIAL(self) -> frozenset[str]:
        """Labels of controls whose use cannot be taken back."""

    @property
    def POWERFUL(self) -> frozenset[str]:
        """Bundles of apps that must never open without a yes."""

    def controls(self, state: State) -> list[Control]:
        """Everything that can be used."""

    def named(self, state: State, label: str) -> Control:
        """A control by its label."""

    def under(self, state: State, x: int, y: int) -> Control | None:
        """The control at a point."""

    def focused(self, state: State) -> Control | None:
        """The control with the keyboard focus."""

    def picture(self, state: State) -> bytes:
        """The screen as a PNG."""

    def click(self, state: State, control: Control | None, *, double: bool = False) -> State:
        """What a click does."""

    def type_text(self, state: State, text: str) -> State:
        """What typing does."""

    def press_keys(self, state: State, keys: tuple[str, ...]) -> State:
        """What keys do."""

    def scroll(self, state: State, x: int, y: int, down: int) -> State:
        """What scrolling at a point does. ``down`` is in thousandths of the screen."""

    def keys_matter(self, keys: tuple[str, ...]) -> bool:
        """Whether a shortcut has a lasting effect."""

    def context(self, state: State, control: Control) -> list[dict[str, str]] | None:
        """What using a control would affect."""

    def read(self, state: State, control: Control | None) -> dict[str, Any]:
        """A control as the app reports it to the core."""

    def find_app(self, name: str) -> dict[str, Any]:
        """The app that would open under this name."""
