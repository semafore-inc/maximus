"""A stand-in for the model, to try the app and the connection without a GPU. It changes nothing."""

from __future__ import annotations

import re

from .checker import GOAL
from .conversation import Conversation
from .models.scripted import ScriptedModel
from .prompt import CHECK_PROMPT

_HEARD = re.compile(r"^(?:heard|typed)[^:]*: (\".*\")$", re.MULTILINE)


def _answer(talk: Conversation) -> str:
    if talk.messages[0].text == CHECK_PROMPT:
        return f"yes {GOAL}"  # all it does is show words, and that needs no proof
    said = _HEARD.findall(talk.messages[-1].text)
    if not said:
        return "done"
    return f"point 500 500 {said[-1]}\ndone"


def demo_model() -> ScriptedModel:
    """Points at the middle of the screen and shows what it heard."""
    return ScriptedModel(then=_answer, first=0.15, per_piece=0.005, name="demo")
