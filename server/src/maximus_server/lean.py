"""A question with few pictures: the first one, and the newest ones. What was said and done stays.

A picture that the model server knows already still costs time. In 272 answers of a hosted model, 1,000
known tokens took 110 ms, and that is one picture. Late in a long task, each step waited 1.7 s for old ones.

But the model forgets what it has read on a picture that is gone. Asked to carry two values from two screens
to a third one, it walked in circles with the newest one or two. So this is not used by the server yet. It
needs a line in which the model writes down what it will need, see ``bench/carry.py``.

Only the newest pictures change from one question to the next. So the model server can go on using what it
knows of everything before them.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from .controls import Controls
from .conversation import NOT_KEPT, Conversation, Message, Picture
from .models import ActionModel, End

NEWEST = 1


def lean(
    conversation: Conversation, *, first: bool = True, newest: int = NEWEST, most: int | None = None
) -> Conversation:
    """The same talk with its first picture, if ``first``, and its ``newest`` ones.

    With ``most``, pictures are only taken away when there are more than that besides the first one, and then
    several at once. In between, a question only adds to the last one, and nothing is read a second time.

    The message that is to be answered keeps all of its pictures.
    """
    places = [
        (at, spot)
        for at, message in enumerate(conversation.messages)
        for spot, part in enumerate(message.parts)
        if isinstance(part, Picture)
    ]
    last = len(conversation.messages) - 1
    recent = places[_gone(len(places) - first, newest, newest if most is None else most) + first :]
    kept = {*recent, *(p for p in places if p[0] == last), *(places[:1] if first else ())}
    if len(kept) == len(places):
        return conversation
    numbers = {_number(conversation, place) for place in kept}
    return Conversation(
        tuple(_message(message, at, kept, numbers) for at, message in enumerate(conversation.messages))
    )


def _gone(count: int, newest: int, most: int) -> int:
    """How many of ``count`` pictures are taken away: always a whole number of blocks."""
    if most < newest:
        raise ValueError("most is less than newest")
    block = most - newest + 1
    return max(0, count - newest) // block * block


def _number(conversation: Conversation, place: tuple[int, int]) -> int:
    part = conversation.messages[place[0]].parts[place[1]]
    return part.number if isinstance(part, Picture) else 0


def _message(message: Message, at: int, kept: set[tuple[int, int]], numbers: set[int]) -> Message:
    """The names of controls go with their picture, which may be in an earlier message."""
    return Message(
        message.role,
        tuple(
            NOT_KEPT if isinstance(part, Picture) and (at, spot) not in kept else part
            for spot, part in enumerate(message.parts)
            if not (isinstance(part, Controls) and part.number not in numbers)
        ),
    )


class Lean:
    """Passes a model on that is asked with few pictures. The caller keeps its whole conversation."""

    def __init__(
        self, model: ActionModel, *, first: bool = True, newest: int = NEWEST, most: int | None = None
    ) -> None:
        self.name = model.name
        self._model, self._first, self._newest, self._most = model, first, newest, most

    def _short(self, conversation: Conversation) -> Conversation:
        return lean(conversation, first=self._first, newest=self._newest, most=self._most)

    def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        return self._model.stream(self._short(conversation), max_tokens=max_tokens)

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._model.warm(self._short(conversation))
