"""One open session: carries its bytes between the device and the runtime, and can end it politely."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncGenerator, Callable

from maximus_server.guests import answer_of

from .frames import BROKEN, POLICY, Frames, close_frame

log = logging.getLogger("maximus.hosting")

_CHUNK = 64 * 1024
#: How long a device may take to accept what waits for it. One that takes nothing must not keep its place.
STALLED = 30.0
#: How long the other side has to answer a goodbye before the connection is cut.
GOODBYE = 0.3
#: How long the runtime may take to open a session.
OPENING = 5.0


class NotOpened(Exception):
    """The runtime has opened no session, so this connection must not reach it any more."""


class Relay:
    """Bytes in both directions. It never looks into a message, except the runtime's first one."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, idle: float | None = None
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._idle = idle
        self._frames = Frames()
        self._opened = False
        self._spoke = float("-inf")  # when the runtime last said something
        self._refused = False
        self._open = asyncio.Event()  # the same as _opened, for those who wait for it
        self._goodbye: tuple[int, str] | None = None
        self._closed = asyncio.Event()

    @property
    def ending(self) -> bool:
        """Whether it was told to end."""
        return self._goodbye is not None

    def end(self, code: int, reason: str) -> None:
        """Closes the session between two messages, now or as soon as the current one is through."""
        if self._goodbye is None:
            self._goodbye = (code, reason)
            if not self._opened:
                self._closed.set()  # there is no WebSocket yet that could be closed
            elif self._frames.between:
                self._say_goodbye()

    async def run(
        self, request: bytes, port: int, found: Callable[[str], None], *, seconds: float | None = None
    ) -> None:
        """Opens the session at the runtime and carries it until one side is gone or it was ended.

        ``found`` gets the runtime's name of the session, before the device does. Nothing that the device sends goes on
        before the runtime has opened a WebSocket: until then it would be another request, and could reach what only
        the front may use, such as the sessions of others. Raises ``NotOpened`` if the runtime opens none.
        """
        inner_reader, inner_writer = await asyncio.open_connection("127.0.0.1", port)
        inner_writer.write(request)
        ways = [
            asyncio.create_task(self._to_the_runtime(inner_writer)),
            asyncio.create_task(self._to_the_device(inner_reader, found)),
            asyncio.create_task(self._closed.wait()),
        ]
        loop = asyncio.get_running_loop()
        limit = loop.call_later(seconds, self.end, POLICY, "max_duration") if seconds is not None else None
        try:
            await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if limit is not None:
                limit.cancel()
            for way in ways:
                way.cancel()
            await asyncio.gather(*ways, return_exceptions=True)
            inner_writer.close()
        if self._refused:
            raise NotOpened
        if self._goodbye is not None and self._opened:
            await self._last_words()

    async def _last_words(self) -> None:
        with contextlib.suppress(OSError, TimeoutError):
            async with asyncio.timeout(GOODBYE):
                await self._writer.drain()
                while await self._reader.read(_CHUNK):
                    pass  # what the device still says has nobody to hear it

    async def _to_the_runtime(self, inner: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError):
            await self._open.wait()
            while True:
                try:
                    async with asyncio.timeout(self._idle):
                        data = await self._reader.read(_CHUNK)
                except TimeoutError:
                    if self._idle is not None and time.monotonic() - self._spoke < self._idle:
                        continue  # the server has something to say, such as that it still sees the same screen
                    self.end(POLICY, "idle_timeout")
                    await self._closed.wait()
                    return
                if not data:
                    return
                inner.write(data)
                await inner.drain()

    async def _to_the_device(self, inner: asyncio.StreamReader, found: Callable[[str], None]) -> None:
        with contextlib.suppress(OSError):
            try:
                async with contextlib.aclosing(answer_of(inner, found)) as pieces:
                    if not await self._opens(pieces):
                        return
                    async for piece in pieces:
                        self._send(piece)
                        await self._drained()
                while data := await inner.read(_CHUNK):
                    self._send(data)
                    await self._drained()
            except ValueError as error:
                log.warning("ended a session that the runtime answered in an unknown way: %s", error)
                self.end(BROKEN, "upstream_error")
            except TimeoutError:
                log.info("ended a session whose device took nothing any more")
                self._writer.transport.abort()

    async def _opens(self, pieces: AsyncGenerator[bytes, None]) -> bool:
        """Passes the runtime's first answer on, if it opens a session. Any other answer stays here."""
        first = b""
        with contextlib.suppress(TimeoutError, StopAsyncIteration):
            async with asyncio.timeout(OPENING):
                first = await anext(pieces)
        if not (first.startswith(b"HTTP/1.1 101 ") and first.endswith(b"\r\n\r\n")):
            log.warning("the runtime opened no session for a connection")
            self._refused = True
            return False
        self._writer.write(first)
        self._opened = True
        self._open.set()
        await self._drained()
        return True

    async def _drained(self) -> None:
        async with asyncio.timeout(STALLED):
            await self._writer.drain()

    def _send(self, data: bytes) -> None:
        """Without a pause in between, so that a goodbye never lands inside a message."""
        self._spoke = time.monotonic()
        if self._closed.is_set():
            return
        if self._goodbye is None:
            self._frames.follow(data)
            self._writer.write(data)
            return
        self._writer.write(data[: self._frames.follow(data, to_the_end_of_one=True)])
        if self._frames.between:
            self._say_goodbye()

    def _say_goodbye(self) -> None:
        assert self._goodbye is not None  # noqa: S101 - only called with one
        self._writer.write(close_frame(*self._goodbye))
        self._closed.set()
