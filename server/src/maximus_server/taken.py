"""What stands in the conversation for a picture that was taken away.

What was done on it, and what came of that, are in the messages around it, which stay as they are. So this
only says what it showed: the names of a few of its controls. They are text from the screen. As a part of the
same kind as the list of a picture that is still there, they are deleted when all pictures have to go.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from .controls import Control, Controls, _encoded

#: So many names are told. The model wrote down what it needs of the others, see ``remember`` in the prompt.
NAMES = 8
GONE = "(taken away"


@dataclass(frozen=True)
class Taken(Controls):
    """The place of a picture, with the controls that it had. Without places: they are of an older screen."""

    @cached_property
    def text(self) -> str:
        """What the model reads instead of the picture. It follows the line with its number."""
        named = [item for item in self.items if item.label.strip()]
        if not named:
            return f"{GONE})"
        names = ", ".join(map(_name, named[:NAMES]))
        more = f" and {len(named) - NAMES} more" if len(named) > NAMES else ""
        return f"{GONE}. Its controls had these names on the screen: {names}{more})"


def _name(item: Control) -> str:
    return f"{item.role.replace(' ', '_')} {_encoded(item.label)}"


__all__ = ["NAMES", "Taken"]
