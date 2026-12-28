"""What many sessions share: the model, and the places of one GPU."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import statistics
import time
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import aclosing
from typing import Any, TypeVar

from maximus_server.controls import Controls
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import ActionModel, End, ModelError, PerSession, TakesPattern
from maximus_server.models.places import InPixelsHeld
from maximus_server.models.profile import PIXELS, Profile
from maximus_server.models.vllm import VllmModel

_T = TypeVar("_T")
SCHEMA = "semafore_engine_load_v1"


class SaltedVllm(VllmModel):
    """vLLM for people who do not know each other.

    vLLM answers faster when it has read the start of a prompt before. Without a salt, that would also be true
    for the start of somebody else's prompt, and the time would tell a stranger what another person has said.
    """

    def __init__(self, *args: Any, **options: Any) -> None:
        super().__init__(*args, **options)
        self._secret = secrets.token_bytes(32)

    def _question(
        self, conversation: Conversation, max_tokens: int, *, stream: bool = True, **more: Any
    ) -> dict[str, Any]:
        salt = self._salt(conversation)
        return super()._question(conversation, max_tokens, stream=stream, cache_salt=salt, **more)

    def _salt(self, conversation: Conversation) -> str:
        """The same for all questions of one session, also when its conversation begins anew.

        A conversation without a key has the one that its first message from the person makes.
        """
        told = hmac.new(self._secret, digestmod=hashlib.sha256)
        if conversation.key:
            told.update(b"session " + conversation.key.encode())
            return told.hexdigest()
        first = next((m for m in conversation.messages if m.role != "system"), None)
        for part in first.parts if first is not None else ():
            text = part.text if isinstance(part, Controls) else part
            data = text.data if isinstance(text, Picture) else text.encode("utf-8", "surrogatepass")
            told.update(len(data).to_bytes(8, "big") + data)
        return told.hexdigest()


def salted(profile: Profile, name: str, base_url: str, **options: Any) -> SaltedVllm | InPixelsHeld:
    """What ``model_from`` of the live server makes, but for people who do not know each other."""
    model = SaltedVllm(name, base_url, profile=profile, **options)
    return InPixelsHeld(model) if profile.places == PIXELS else model


class SharedModel:
    """The action model of all sessions. It knows how busy it is, and can be told to stop."""

    def __init__(self, model: ActionModel, clock: Callable[[], float] = time.monotonic) -> None:
        self._model = model
        self._clock = clock
        self._stopped = False
        self._waiting: set[asyncio.Timeout] = set()
        self._running = 0
        self._last = clock()
        self._firsts: deque[tuple[float, float]] = deque(maxlen=50)

    @property
    def name(self) -> str:
        """See :class:`~maximus_server.models.ActionModel`."""
        return self._model.name

    def quiet_for(self) -> float:
        """Seconds since the model last worked for anybody."""
        return 0.0 if self._running else self._clock() - self._last

    def first_piece(self, within: float = 30.0) -> float | None:
        """How long answers took to begin lately: the middle value, or ``None`` if there were too few."""
        after = self._clock() - within
        recent = [took for at, took in self._firsts if at >= after]
        return statistics.median(recent) if len(recent) >= 5 else None

    def stop(self) -> None:
        """Every answer breaks off now, and none begins. The sessions then end their requests as failed."""
        self._stopped = True
        now = asyncio.get_running_loop().time()
        for waiting in self._waiting:
            waiting.reschedule(now)

    def for_session(self) -> ActionModel:
        """See :class:`~maximus_server.models.PerSession`. What one session costs is counted apart."""
        return _OneSession(self, self._model.for_session()) if isinstance(self._model, PerSession) else self

    def for_checks(self) -> ActionModel:
        """See :class:`~maximus_server.models.PerSession`. Without this, nobody would ask for the one above."""
        return _OneSession(self, self._model.for_checks()) if isinstance(self._model, PerSession) else self

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        async with aclosing(self.watched(self._model.stream(conversation, max_tokens=max_tokens))) as pieces:
            async for piece in pieces:
                yield piece

    async def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.TakesPattern`. Without the pattern if the model takes none."""
        if isinstance(self._model, TakesPattern):
            answer = self._model.stream_matching(conversation, max_tokens=max_tokens, pattern=pattern)
        else:
            answer = self._model.stream(conversation, max_tokens=max_tokens)
        async with aclosing(self.watched(answer)) as pieces:
            async for piece in pieces:
                yield piece

    async def watched(self, answer: AsyncGenerator[str | End, None]) -> AsyncGenerator[str | End, None]:
        """Passes an answer on, sees how long it takes, and ends it when the server has to stop."""
        asked, begun = self._clock(), False
        self._running += 1
        try:
            async with aclosing(answer) as pieces:
                while True:
                    try:
                        piece = await self._unless_stopped(anext(pieces))
                    except StopAsyncIteration:
                        return
                    if not begun:
                        begun = True
                        self._firsts.append((self._clock(), self._clock() - asked))
                    yield piece
        except ModelError as error:
            if not error.again or not error.after:
                raise
            # A service that is busy says when to come back. That is waited for here, so that a stop can end it.
            await self._unless_stopped(asyncio.sleep(error.after))
            raise ModelError(str(error), tell=error.tell) from None
        finally:
            self._running -= 1
            self._last = self._clock()

    async def _unless_stopped(self, coming: Awaitable[_T]) -> _T:
        if self._stopped:
            if isinstance(coming, Coroutine):
                coming.close()
            raise ModelError("the server is stopping")
        try:
            async with asyncio.timeout(None) as waiting:
                self._waiting.add(waiting)
                try:
                    return await coming
                finally:
                    self._waiting.discard(waiting)
        except TimeoutError:
            raise ModelError("the server is stopping" if self._stopped else "the model was too slow") from None

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self.have_read(self._model, conversation)

    async def have_read(self, model: ActionModel, conversation: Conversation) -> None:
        """Has this model read something, unless the server is stopping."""
        if self._stopped:
            raise ModelError("the server is stopping")
        await model.warm(conversation)


class _OneSession:
    """The shared model for one session, which has a limit of its own."""

    def __init__(self, shared: SharedModel, model: ActionModel) -> None:
        self.name = model.name
        self._shared, self._model = shared, model

    def for_session(self) -> ActionModel:
        """See :class:`~maximus_server.models.PerSession`."""
        return self._shared.for_session()

    def for_checks(self) -> ActionModel:
        """See :class:`~maximus_server.models.PerSession`. Checks count for the same session."""
        model = self._model.for_checks() if isinstance(self._model, PerSession) else self._model
        return _OneSession(self._shared, model)

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        async with aclosing(self._shared.watched(self._model.stream(conversation, max_tokens=max_tokens))) as pieces:
            async for piece in pieces:
                yield piece

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._shared.have_read(self._model, conversation)


class Places:
    """How many sessions this copy of the server takes."""

    def __init__(self, total: int, *, slow: float, model: SharedModel) -> None:
        self.total = total
        self.taken = 0
        self._slow = slow
        self._model = model

    @property
    def free(self) -> bool:
        """Whether one more session has a place. Those that are here keep theirs."""
        return self.taken < self.total and not self.busy

    @property
    def busy(self) -> bool:
        """Whether the model already keeps the people waiting who are here. One person alone is never too many."""
        first = self._model.first_piece()
        return self.taken > 1 and first is not None and first > self._slow

    def report(self, *, serving: bool) -> dict[str, object]:
        """How full it is, in the form that Semafore reads. It says nothing about anybody."""
        return {
            "schema": SCHEMA,
            "enabled": True,
            "active_streams": self.taken,
            "capacity_streams": self.total,
            "accepting": serving and self.free,
        }
