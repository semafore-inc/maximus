"""Models that give places in pixels, behind the 0 to 1000 of the line format.

Some models were trained to answer in pixels and convert badly when they are told another scale. This tells
such a model the size of the picture and turns its places into thousandths, line by line, so that the rest of
the server does not have to know.
"""

from __future__ import annotations

import io
import re
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import replace

from PIL import Image

from maximus_server.conversation import Conversation, Message, Picture
from maximus_server.models import ActionModel, End
from maximus_server.prompt import ACTION_PROMPT

RULE = "X, Y, W and H run from 0 to 1000 across the picture."
_NUMBERS = r"(?P<numbers>-?\d+(?: -?\d+)*)"
#: The verbs whose numbers are places. ``scroll`` ends with two distances, which are not.
_LINE = re.compile(
    rf"^(?P<verb>click|double|right|drag|point|highlight|circle|arrow|note|scroll) {_NUMBERS}(?P<rest>.*)$"
)
_POINTED = re.compile(r"(?<=the person pointed at )(\d+) (\d+)(?= in picture)")
_LISTED = re.compile(r'(?<=" at )(\d+) (\d+)$', re.MULTILINE)  #: See :class:`bench.helped.Names`.


def in_pixels_rule(width: int, height: int) -> str:
    """What the model is told instead of :data:`RULE`."""
    return (
        f"X, Y, W and H are pixels of the picture, which is {width} wide and {height} high. "
        "The top left corner is 0 0."
    )


class InPixels:
    """Passes a model on that is asked for pixels, and speaks thousandths to everybody else."""

    def __init__(self, model: ActionModel) -> None:
        self.name = model.name
        self._model = model

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`. A line is passed on when it is whole."""
        width, height = _size(conversation)
        asked = in_pixels(conversation, width, height)
        rest = ""
        async with aclosing(self._model.stream(asked, max_tokens=max_tokens)) as pieces:
            async for piece in pieces:
                if isinstance(piece, End):
                    if rest:
                        yield _line(rest, _to_thousandths(width, height))
                    yield piece
                    return
                *whole, rest = (rest + piece).split("\n")
                # An empty piece says that the model has begun to write.
                yield "".join(f"{_line(line, _to_thousandths(width, height))}\n" for line in whole)

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._model.warm(in_pixels(conversation, *_size(conversation)))


Convert = Callable[[int, bool], int]  #: A number, and whether it runs down the picture instead of across.


def _to_thousandths(width: int, height: int) -> Convert:
    return lambda n, down: round(n * 1000 / (height if down else width))


def _to_pixels(width: int, height: int) -> Convert:
    return lambda n, down: round(n * (height if down else width) / 1000)


def _line(line: str, convert: Convert) -> str:
    found = _LINE.match(line.rstrip("\r"))
    if found is None:
        return line
    numbers = [int(n) for n in found["numbers"].split()]
    turned = [convert(n, bool(at % 2)) for at, n in enumerate(numbers)]
    return " ".join([found["verb"], *map(str, turned)]) + found["rest"]


def _size(conversation: Conversation) -> tuple[int, int]:
    """The size of the first picture. All pictures of a session have the same."""
    for message in conversation.messages:
        for part in message.parts:
            if isinstance(part, Picture):
                with Image.open(io.BytesIO(part.data)) as image:
                    return image.size
    return 1000, 1000


def in_pixels(conversation: Conversation, width: int, height: int) -> Conversation:
    """The conversation as this model has to see it. The same text always turns into the same text."""
    if conversation.messages[0].role != "system" or RULE not in conversation.messages[0].text:
        return conversation  # a check has no places
    first, *others = conversation.messages
    told = replace(first, parts=(first.text.replace(RULE, in_pixels_rule(width, height)),))
    convert = _to_pixels(width, height)
    return Conversation((told, *(_message(m, convert) for m in others)))


def _message(message: Message, convert: Convert) -> Message:
    def point(found: re.Match[str]) -> str:
        return f"{convert(int(found[1]), False)} {convert(int(found[2]), True)}"

    def turn(text: str) -> str:
        if message.role == "assistant":
            return "\n".join(_line(line, convert) for line in text.split("\n"))
        found = _POINTED.sub(point, text)
        return _LISTED.sub(point, found) if found.startswith("controls in picture ") else found

    return replace(message, parts=tuple(turn(p) if isinstance(p, str) else p for p in message.parts))


assert RULE in ACTION_PROMPT  # noqa: S101  # the server's prompt has changed: change RULE with it
