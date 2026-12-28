"""How a question is sent: in pieces, because it holds many megabytes of pictures."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterable, Mapping
from typing import Any

from ..conversation import Conversation
from . import as_openai


def posted(
    settings: Mapping[str, Any], conversation: Conversation, *, marked: bool = False
) -> dict[str, Any]:
    """What ``httpx`` sends for these settings and this conversation. Others get their turn in between."""
    pieces = (
        json.dumps(settings).encode()[:-1],
        b',"messages":',
        *as_openai(conversation, marked=marked),
        b"}",
    )
    length = sum(map(len, pieces))
    headers = {"Content-Type": "application/json", "Content-Length": str(length)}
    return {"content": _one_by_one(pieces), "headers": headers}


def sent(question: Mapping[str, Any], pictures: int) -> str:
    """How much goes with this question, for the log."""
    return f"sent {pictures} pictures, {int(question['headers']['Content-Length']) / 1000:.0f} KB"


async def _one_by_one(pieces: Iterable[bytes]) -> AsyncIterator[bytes]:
    for piece in pieces:
        yield piece
        await asyncio.sleep(0)
