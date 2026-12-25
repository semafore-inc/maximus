"""What the model has been told, as a list that only grows.

A model server can reuse its work on a prompt only while the start of that prompt stays the same. So
nothing here edits an earlier message. A shorter conversation is a new one, prepared in an idle moment.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from functools import cached_property
from typing import Literal

from .controls import Controls

Role = Literal["system", "user", "assistant"]

#: Rough sizes for deciding when to shorten. A 1280 by 800 picture is about 1,000 tokens for these models.
PICTURE_TOKENS = 1000
CHARS_PER_TOKEN = 3.5
#: Stands where a picture was that had to be deleted.
NOT_KEPT = "(not kept)"


@dataclass(frozen=True)
class Picture:
    """A picture in the conversation."""

    number: int
    media_type: str
    data: bytes = field(repr=False)

    @cached_property
    def json(self) -> bytes:
        """The picture as a part of an OpenAI chat message. Made once, because it takes milliseconds."""
        url = json.dumps(f"data:{self.media_type};base64,").encode()[:-1]
        return b'{"type":"image_url","image_url":{"url":%b%b"}}' % (url, base64.b64encode(self.data))


Part = str | Picture | Controls


@dataclass(frozen=True)
class Message:
    """One message."""

    role: Role
    parts: tuple[Part, ...]

    @property
    def text(self) -> str:
        """Its text without pictures, and without the names that these show."""
        return "\n".join(p for p in self.parts if isinstance(p, str))


@dataclass(frozen=True)
class Conversation:
    """Messages in order. ``add`` returns a longer conversation and leaves this one as it is."""

    messages: tuple[Message, ...] = ()

    def add(self, role: Role, *parts: Part) -> Conversation:
        """This conversation with one more message."""
        return Conversation((*self.messages, Message(role, parts)))

    def with_system(self, text: str) -> Conversation:
        """The same with another first message, which holds the rules."""
        rest = self.messages[1:] if self.messages and self.messages[0].role == "system" else self.messages
        return Conversation((Message("system", (text,)), *rest))

    def without_pictures(self) -> Conversation:
        """The same words, and always a new conversation. The lists of controls go with their pictures."""
        return Conversation(
            tuple(
                Message(
                    m.role,
                    tuple(
                        p if isinstance(p, str) else NOT_KEPT for p in m.parts if not isinstance(p, Controls)
                    ),
                )
                for m in self.messages
            )
        )

    @property
    def pictures(self) -> int:
        """How many pictures it holds."""
        return sum(isinstance(p, Picture) for m in self.messages for p in m.parts)

    @property
    def tokens(self) -> int:
        """A rough size, only for deciding when to shorten."""
        texts = (p.text if isinstance(p, Controls) else p for m in self.messages for p in m.parts)
        chars = sum(len(text) for text in texts if isinstance(text, str))
        return int(chars / CHARS_PER_TOKEN) + self.pictures * PICTURE_TOKENS
