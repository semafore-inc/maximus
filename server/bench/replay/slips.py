"""How the real models wrote their lines, for a made-up one that knows the right ones.

The shares are those of the runs of 27 December 2026 with two hosted models: how many of 42 texts were written
in which form, and of 76 clicks. None of the texts was in the format of the prompt.
"""

from __future__ import annotations

import random
from collections.abc import Mapping

from maximus_server.prompt import quoted

from .same import meant
from .scene import Place

#: How a text was written, and how often.
TEXTS = (("placed", 27), ("bare", 9), ("place only", 3), ("reference", 2), ("one word", 1))
CLICKS = (("right", 69), ("beside", 4), ("no name", 2), ("no role", 1))
RAW = 0.6  #: So often a text with tabs has them as they are, and not spelled out as JSON wants them.
BESIDE = 45  #: Thousandths of the screen. Such a click ended as failed, and the next one hit.


def _pick(chances: tuple[tuple[str, int], ...], luck: random.Random) -> str:
    names, weights = zip(*chances, strict=True)
    return str(luck.choices(names, weights)[0])


def slip(line: str, places: Mapping[str, Place], luck: random.Random) -> str:
    """The line as a real model may write it. It always means the same."""
    step = meant(line)
    if step is None or step.label is None:
        return line
    if step.kind == "type":
        role, x, y = places.get(step.label, ("field", 500, 500))
        text = quoted(step.text or "")
        if "\\t" in text and luck.random() < RAW:
            text = text.replace("\\t", "\t").replace("\\n", "\n")
        return {
            "bare": f"type {text}",
            "placed": f'type {x} {y} {role} "{step.label}" {text}',
            "place only": f"type {x} {y} {text}",
            "one word": f"type {x} {y} {role} {text}",
            "reference": f"type A1 {text}",
        }[_pick(TEXTS, luck)]
    if step.kind == "click":
        return {
            "right": line,
            "beside": f'click {step.x} {(step.y or 0) - BESIDE} {step.role} "{step.label}"',
            "no role": f'click {step.x} {step.y} "{step.label}"',
            "no name": f"click {step.x} {step.y}",
        }[_pick(CLICKS, luck)]
    return line
