"""What differs from model to model. It stands in the model's file, so that a new model needs no code.

The files are in ``deploy/models/``. Everything there but ``live`` is for running the model. ``live`` is for
whoever asks it: this server, and the comparison in ``bench/``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ..settings import BadSettings

#: Both are needed. The first turns thinking off. The second keeps earlier answers in the prompt exactly
#: as they were written, without which the Qwen3.6 template rewrites them and prompt reuse is lost.
NO_THINKING = {"enable_thinking": False, "preserve_thinking": True}
THOUSANDTHS, PIXELS = "thousandths", "pixels"
#: These belong to the question itself.
_OURS = frozenset(
    {"model", "messages", "max_tokens", "stream", "stream_options", "temperature", "structured_outputs"}
)
#: The hosted service that the model was tested at. A person's screen never goes there by itself: this server
#: reads it only if ``MAXIMUS_MODEL_SERVICE`` is set.
TESTED_WITH = "tested_with"
#: Who is asked there, the first choice first, if that is not who it was tested with.
PROVIDERS = "providers"
MOST_THINKING = 32_000
#: What helps a hosted service to know the start of a question again. Many do that without any help.
#: ``session`` sends a made-up name for each session, so that its questions reach the same machine.
#: ``marks`` says up to where a question can be remembered. Some charge more for reading what is marked.
HINTS = SESSION, MARKS = ("session", "marks")


@dataclass(frozen=True)
class Profile:
    """How a model has to be asked."""

    request: Mapping[str, Any] = field(
        default_factory=lambda: MappingProxyType({"chat_template_kwargs": NO_THINKING})
    )  #: Sent along with every question: how to turn thinking down, or how large the model sees a picture.
    think_tokens: int = 0  #: More room for an answer, for a model that cannot stop thinking.
    temperature: float = 0
    places: str = THOUSANDTHS  #: Or :data:`PIXELS`. How the model gives places.
    held: bool = False  #: Whether the model server holds it to the line format while it writes.
    tested_with: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))  #: See above.
    providers: tuple[str, ...] = ()
    hints: tuple[str, ...] = ()  #: Of :data:`HINTS`. Only a hosted service gets them.


DEFAULT = Profile()


def profile_from(live: object) -> Profile:
    """Reads the object ``live`` of a model's file. Anything it does not know is a :class:`BadSettings`."""
    if not isinstance(live, Mapping):
        raise BadSettings("`live` must be an object")
    known = {name: value for name, value in live.items() if name not in (TESTED_WITH, PROVIDERS)}
    if unknown := sorted(known.keys() - _CHECKS.keys()):
        raise BadSettings(f"`live` has unknown keys: {', '.join(map(str, unknown))}")
    for name, value in known.items():
        fine, wanted = _CHECKS[name]
        if not fine(value):
            raise BadSettings(f"`live.{name}` must be {wanted}")
    if not _is_names(live.get(TESTED_WITH, {})):
        raise BadSettings(f"`live.{TESTED_WITH}` must be an object with texts")
    providers = live.get(PROVIDERS, [])
    if not isinstance(providers, list) or not all(isinstance(name, str) and name for name in providers):
        raise BadSettings(f"`live.{PROVIDERS}` must be a list of names")
    tested = MappingProxyType(dict(live.get(TESTED_WITH, {})))
    named = {**known, "hints": tuple(known.get("hints", ()))}
    return Profile(**named, tested_with=tested, providers=tuple(providers))


def _is_number(value: object, low: float, high: float, kinds: type | tuple[type, ...]) -> bool:
    return isinstance(value, kinds) and not isinstance(value, bool) and low <= value <= high  # type: ignore[operator]


def _is_names(value: object) -> bool:
    return isinstance(value, Mapping) and all(isinstance(text, str) for text in value.values())


def _is_hints(value: object) -> bool:
    return isinstance(value, list) and all(value.count(hint) == 1 and hint in HINTS for hint in value)


_CHECKS: Mapping[str, tuple[Any, str]] = MappingProxyType({
    "request": (
        lambda v: isinstance(v, Mapping) and not v.keys() & _OURS,
        f"an object without {', '.join(sorted(_OURS))}",
    ),
    "think_tokens": (lambda v: _is_number(v, 0, MOST_THINKING, int), f"a whole number up to {MOST_THINKING}"),
    "temperature": (lambda v: _is_number(v, 0, 2, (int, float)), "a number from 0 to 2"),
    "places": (lambda v: v in (THOUSANDTHS, PIXELS), f"{THOUSANDTHS} or {PIXELS}"),
    "hints": (_is_hints, f"a list with any of {', '.join(HINTS)}, each only once"),
    "held": (lambda v: isinstance(v, bool), "true or false"),
})  # fmt: skip


def read_live(file: Path) -> Mapping[str, Any]:
    """The object ``live`` of a model's file. Without one, nothing about the model is special."""
    try:
        about = json.loads(file.read_text("utf-8"))
    except (OSError, ValueError):
        raise BadSettings(f"the file of the model {file.stem} cannot be read") from None
    live = about.get("live", {}) if isinstance(about, dict) else None
    if not isinstance(live, dict):
        raise BadSettings(f"the file of the model {file.stem} makes no sense")
    return live


def read_profile(file: Path) -> Profile:
    """How the model of this file has to be asked."""
    try:
        return profile_from(read_live(file))
    except BadSettings as bad:
        raise BadSettings(f"{file.name}: {bad}") from None
