"""Holds a vLLM model to the line format while it writes, with vLLM's structured output."""

from __future__ import annotations

from typing import Any

from maximus_server.conversation import Conversation
from maximus_server.models.vllm import VllmModel
from maximus_server.prompt import CHECK_PROMPT

_THOUSANDTHS = r"(0|[1-9][0-9]{0,2}|1000)"
_PIXELS = r"(0|[1-9][0-9]{0,3})"
_T = r'"([^"\\\r\n\t]|\\["\\/n])+"'
_ROLE = r"[a-z][a-z_]{0,31}"
_KEY = (
    r"((cmd|ctrl|alt|shift|fn)\+){0,3}"
    r"(enter|tab|space|esc|delete|backspace|up|down|left|right|home|end|pageup|pagedown|plus|f[1-9]|f1[0-2]|"
    r"[a-z0-9,./;=-])"
)


def _answer(n: str) -> str:
    """Lines of ``LINE_FORMAT.md``. All that fits is in the format; the rarest forms are left out."""
    line = "|".join(
        (
            rf"(click|double|right) {n} {n} {_ROLE} {_T}",
            rf"drag {n} {n} {n} {n} {_ROLE} {_T}",
            rf"scroll {n} {n} -?{n} -?{n}",
            rf"type {_ROLE} {_T} {_T}",
            rf"key {_KEY}",
            rf"(open|say|title|ask|change|fail) {_T}",
            rf"(point|highlight|circle) {n} {n}( {n} {n})?( {_T})?",
            rf"arrow {n} {n} {n} {n}( {_T})?",
            rf"note( {n} {n})? {_T}",
            rf"clear|wait|ignore|done( {_T})?",
        )
    )
    return rf"({line})(\n({line}))*\n?"


ANSWER = _answer(_THOUSANDTHS)
IN_PIXELS = _answer(_PIXELS)


class StrictVllm(VllmModel):
    """As :class:`VllmModel`, but the model cannot write anything that is not in the format."""

    #: What an answer must match. :data:`IN_PIXELS` is for a model behind :class:`~bench.places.InPixels`.
    pattern = ANSWER

    def _body(self, conversation: Conversation, max_tokens: int, stream: bool) -> dict[str, Any]:
        body = super()._body(conversation, max_tokens, stream)
        if conversation.messages[0].text == CHECK_PROMPT:
            return body  # the checker brings a pattern of its own
        return {**body, "structured_outputs": {"regex": self.pattern}}


class StrictPixels(StrictVllm):
    """The same for a model that answers in pixels."""

    pattern = IN_PIXELS
