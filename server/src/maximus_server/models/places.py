"""Models that give places in pixels, behind the 0 to 1000 of the line format.

Some models were trained to answer in pixels and convert badly when they are told another scale. This tells
such a model the size of the picture and turns its places into thousandths, line by line, so that the rest of
the server does not have to know.
"""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import replace

from ..controls import Controls
from ..conversation import Conversation, Message, Part, Picture, Sharp
from ..prompt import ACTION_PROMPT
from . import ActionModel, End, ModelError
from .vllm import VllmModel

RULE = "X, Y, W and H run from 0 to 1000 across the picture."
_NUMBERS = r"(?P<numbers>-?\d+(?: -?\d+)*)"
#: The verbs whose numbers are places. ``scroll`` ends with two distances, which are not.
_LINE = re.compile(
    rf"^(?P<verb>click|double|right|drag|type|point|highlight|circle|arrow|note|scroll) {_NUMBERS}"
    r"(?P<rest>.*)$"
)
_POINTED = re.compile(r"(?<=the person pointed at )(\d+) (\d+)(?= in picture)")

#: How ``pieces.py`` says where a part of the screen is.
_PART = re.compile(r"(?<=, but for this part from )(\d+) (\d+) to (\d+) (\d+)(?=:$)")

#: What each kind of JPEG picture has before its size.
_SIZES = frozenset({*range(0xC0, 0xD0)} - {0xC4, 0xC8, 0xCC})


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

    def _asked(self, conversation: Conversation) -> tuple[Conversation, tuple[int, int]]:
        width, height = _size(conversation)
        return in_pixels(conversation, width, height), (width, height)

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`. A line is passed on when it is whole."""
        asked, (width, height) = self._asked(conversation)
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
        await self._model.warm(self._asked(conversation)[0])


class InPixelsHeld(InPixels):
    """The same for a model that can be held to a pattern. That is for checks, which have no places."""

    def __init__(self, model: VllmModel) -> None:
        super().__init__(model)
        self._held = model

    def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.TakesPattern`."""
        return self._held.stream_matching(conversation, max_tokens=max_tokens, pattern=pattern)

    async def close(self) -> None:
        """Closes the connections."""
        await self._held.close()


Point = Callable[[re.Match[str]], str]  #: Turns the two numbers that a pattern found.
More = Callable[[str, Point], str]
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
    """The size of the newest picture, because that is the one that steps are for."""
    for message in reversed(conversation.messages):
        for part in reversed(message.parts):
            # A sharp view and a part of a picture say nothing of all of it.
            if isinstance(part, Picture) and not isinstance(part, Sharp) and not hasattr(part, "of"):
                if (size := size_of(part.data)) is None:
                    raise ModelError("the size of a picture is unknown, so no place on it can be told")
                return size
    return 1000, 1000


def size_of(data: bytes) -> tuple[int, int] | None:
    """Width and height of a PNG or JPEG picture, from its first bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    at = 2 if data.startswith(b"\xff\xd8") else len(data)
    while at + 9 <= len(data) and data[at] == 0xFF:
        if data[at + 1] in _SIZES:
            return int.from_bytes(data[at + 7 : at + 9], "big"), int.from_bytes(data[at + 5 : at + 7], "big")
        at += 2 + int.from_bytes(data[at + 2 : at + 4], "big")
    return None


def in_pixels(
    conversation: Conversation, width: int, height: int, more: More = lambda text, _: text
) -> Conversation:
    """The conversation as this model has to see it. The same text always turns into the same text.

    ``more`` turns places that only the caller knows about.
    """
    if conversation.messages[0].role != "system" or RULE not in conversation.messages[0].text:
        return conversation  # a check has no places
    first, *others = conversation.messages
    told = replace(first, parts=(first.text.replace(RULE, in_pixels_rule(width, height)),))
    convert = _to_pixels(width, height)
    return conversation.with_messages((told, *(_message(m, convert, more) for m in others)))


def _message(message: Message, convert: Convert, more: More) -> Message:
    def point(found: re.Match[str]) -> str:
        return f"{convert(int(found[1]), False)} {convert(int(found[2]), True)}"

    def part_of(found: re.Match[str]) -> str:
        x, y, right, bottom = (convert(int(n), bool(at % 2)) for at, n in enumerate(found.groups()))
        return f"{x} {y} to {right} {bottom}"

    def turn(text: str) -> str:
        if message.role == "assistant":
            return "\n".join(_line(line, convert) for line in text.split("\n"))
        return more(_PART.sub(part_of, _POINTED.sub(point, text)), point)

    def turn_part(part: Part) -> Part:
        if isinstance(part, Controls):
            return part.moved(lambda x, y: (convert(x, False), convert(y, True)))
        return turn(part) if isinstance(part, str) else part

    return replace(message, parts=tuple(map(turn_part, message.parts)))


assert RULE in ACTION_PROMPT  # noqa: S101  # the server's prompt has changed: change RULE with it
