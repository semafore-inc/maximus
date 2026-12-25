"""A model served by vLLM, or by anything else with the same OpenAI-compatible interface."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Iterable, Mapping
from contextlib import aclosing
from typing import Any

import httpx

from ..conversation import Conversation
from . import End, ModelError, as_openai
from .held import IN_PIXELS, IN_THOUSANDTHS
from .profile import DEFAULT, PIXELS, Profile

log = logging.getLogger("maximus.model")


class _Refused(ModelError):
    """The model server did not take the question as it was."""


class VllmModel:
    """Streams answers from ``base_url``. Closing a stream early makes vLLM stop writing."""

    def __init__(
        self,
        name: str,
        base_url: str,
        *,
        api_key: str | None = None,
        profile: Profile = DEFAULT,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._fixed = {**profile.request, "model": name, "temperature": profile.temperature}
        self._more_room = profile.think_tokens
        self._lines = (IN_PIXELS if profile.places == PIXELS else IN_THOUSANDTHS) if profile.held else None
        self._timeout = httpx.Timeout(timeout, connect=5.0)
        self._transport = transport
        self._http: httpx.AsyncClient | None = None
        self.takes_patterns = True  #: Until the model server refuses one.

    def _client(self) -> httpx.AsyncClient:
        # Made on first use, because it belongs to the loop that uses it.
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=self._timeout,
                headers=self._headers,
                transport=self._transport,
                trust_env=False,  # a proxy set for something else must not get the pictures or the key
            )
        return self._http

    def _question(
        self, conversation: Conversation, max_tokens: int, *, stream: bool = True, **more: Any
    ) -> dict[str, Any]:
        """What to send, in pieces, so that others get their turn in between."""
        settings = {**self._fixed, "max_tokens": max_tokens, "stream": stream, **more}
        if stream:
            settings = {**settings, "stream_options": {"include_usage": True}}
        pieces = (json.dumps(settings).encode()[:-1], b',"messages":', *as_openai(conversation), b"}")
        length = sum(map(len, pieces))
        headers = {"Content-Type": "application/json", "Content-Length": str(length)}
        return {"content": _one_by_one(pieces), "headers": headers}

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`. Held to the line format if the profile says so."""
        if self._lines is None:
            answer = self._answer(self._question(conversation, max_tokens + self._more_room))
        else:
            answer = self.stream_matching(conversation, max_tokens=max_tokens, pattern=self._lines)
        async with aclosing(answer) as pieces:
            async for piece in pieces:
                yield piece

    async def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.TakesPattern`. Without one if the server takes none."""
        refused, most = False, max_tokens + self._more_room
        if self.takes_patterns:
            held = self._question(conversation, most, structured_outputs={"regex": pattern})
            try:
                async with aclosing(self._answer(held)) as pieces:
                    async for piece in pieces:
                        yield piece
                return
            except _Refused:
                refused = True
        async with aclosing(self._answer(self._question(conversation, most))) as pieces:
            async for piece in pieces:
                if refused and self.takes_patterns:  # the same question works without one
                    self.takes_patterns = False
                    log.warning("the model server takes no patterns. It is asked without them from now on")
                yield piece

    async def _answer(self, question: Mapping[str, Any]) -> AsyncGenerator[str | End, None]:
        reason: str | None = None
        thought = False
        usage: Mapping[str, Any] = {}
        try:
            async with self._client().stream("POST", self._url, **question) as response:
                if response.status_code in (400, 422):
                    raise _Refused(f"the model server answered {response.status_code}")
                if response.status_code != 200:
                    raise ModelError(f"the model server answered {response.status_code}")
                async for event in _events(response):
                    usage = event.get("usage") or usage
                    for choice in event.get("choices") or []:
                        delta = choice.get("delta") or {}
                        thought |= bool(delta.get("reasoning") or delta.get("reasoning_content"))
                        reason = choice.get("finish_reason") or reason
                        if text := delta.get("content"):
                            yield text
        except httpx.HTTPError as error:
            raise ModelError(f"the model server failed: {type(error).__name__}") from None
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        yield End(
            reason == "stop",
            usage.get("prompt_tokens"),
            cached,
            usage.get("completion_tokens"),
            thought,
        )

    async def warm(self, conversation: Conversation) -> None:
        """Asks for a single token, so that the server has read the conversation."""
        try:
            response = await self._client().post(self._url, **self._question(conversation, 1, stream=False))
        except httpx.HTTPError as error:
            raise ModelError(f"the model server failed: {type(error).__name__}") from None
        if response.status_code != 200:
            raise ModelError(f"the model server answered {response.status_code}")

    async def close(self) -> None:
        """Closes the connections."""
        if self._http is not None:
            await self._http.aclose()
            self._http = None


async def _one_by_one(pieces: Iterable[bytes]) -> AsyncIterator[bytes]:
    for piece in pieces:
        yield piece
        await asyncio.sleep(0)


async def _events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            event = json.loads(data)
        except ValueError:
            raise ModelError("the model server sent something unreadable") from None
        if not isinstance(event, dict) or "error" in event:
            raise ModelError("the model server reported an error")
        yield event
