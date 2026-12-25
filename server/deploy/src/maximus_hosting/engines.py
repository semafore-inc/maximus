"""The programs beside the server, such as vLLM: started with it, watched, and ended with it.

What they print could hold what a person said, for example in the text of an error. So once a program is ready,
only lines of a known shape are passed on, and of errors only their kind.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import secrets
import signal
import socket
from collections.abc import Mapping
from dataclasses import dataclass

import httpx

log = logging.getLogger("maximus.hosting")

_WATCH = 5.0  #: How often a program is asked whether it is well.
_MISSED = 3  #: How many answers may be missing in a row.
_KIND = re.compile(r"(?:^|\s)((?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception))\b(?=:|$)")
_NUMBERS = re.compile(
    r"Avg prompt throughput: [\d.]+ tokens/s, Avg generation throughput: [\d.]+ tokens/s, "
    r"Running: \d+ reqs, Waiting: \d+ reqs"
)


class EngineGone(RuntimeError):
    """A program beside the server ended or does not answer. The server cannot go on without it."""


@dataclass(frozen=True)
class Command:
    """How to start a program. ``{port}`` stands for the port that it shall listen on."""

    name: str
    words: tuple[str, ...]
    health: str


def what_may_be_said(line: str) -> str | None:
    """The part of a line of a running program that holds nobody's words."""
    if numbers := _NUMBERS.search(line):
        return numbers[0]
    if kind := _KIND.search(line):
        return kind[1]
    return None


def environment(env: Mapping[str, str], key: str) -> dict[str, str]:
    """What the program may know: nothing of ours, and to tell nobody anything. Nor may it load our packages."""
    ours = ("MAXIMUS_", "SEMA", "PYTHONPATH")
    kept = {name: value for name, value in env.items() if not name.startswith(ours)}
    quiet = {"VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1", "HF_HUB_OFFLINE": "1", "PYTHONUNBUFFERED": "1"}
    return {**kept, **quiet, "VLLM_API_KEY": key}


class Engine:
    """One program beside the server."""

    def __init__(self, command: Command, env: Mapping[str, str]) -> None:
        self.name = command.name
        self.key = secrets.token_urlsafe(24)  # so that nothing else on this machine can use it
        self.port = _free_port()
        self._command = command
        self._env = environment(env, self.key)
        self._process: asyncio.subprocess.Process | None = None
        self._reading: asyncio.Task[None] | None = None
        self._ready = False

    @property
    def url(self) -> str:
        """Where it listens."""
        return f"http://127.0.0.1:{self.port}"

    async def start(self, seconds: float) -> None:
        """Starts the program, and returns when it is ready."""
        words = [word.replace("{port}", str(self.port)) for word in self._command.words]
        try:
            self._process = await asyncio.create_subprocess_exec(
                *words,
                env=self._env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,  # so that its helpers can be ended with it
            )
        except OSError as error:
            raise EngineGone(f"{self.name} could not be started: {type(error).__name__}") from None
        self._reading = asyncio.create_task(self._read(self._process))
        async with httpx.AsyncClient(trust_env=False, timeout=5) as http:
            try:
                async with asyncio.timeout(seconds):
                    while not await self._well(http):
                        await self._gone(0.25)
            except TimeoutError:
                raise EngineGone(f"{self.name} was not ready after {seconds:g} s") from None
        self._ready = True

    async def watch(self) -> None:
        """Raises :class:`EngineGone` when the program ends or stops answering. Never returns."""
        missed = 0
        async with httpx.AsyncClient(trust_env=False, timeout=5) as http:
            while True:
                await self._gone(_WATCH)
                missed = 0 if await self._well(http) else missed + 1
                if missed >= _MISSED:
                    raise EngineGone(f"{self.name} does not answer any more")

    async def stop(self, seconds: float) -> None:
        """Ends the program and everything that it started."""
        process = self._process
        if process is None:
            return
        self._signal(signal.SIGTERM)
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await process.wait()
        self._signal(signal.SIGKILL)  # also for helpers that outlived it
        await process.wait()
        if self._reading is not None:
            self._reading.cancel()
            await asyncio.gather(self._reading, return_exceptions=True)

    def _signal(self, number: signal.Signals) -> None:
        if self._process is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._process.pid, number)

    async def _well(self, http: httpx.AsyncClient) -> bool:
        try:
            return (await http.get(self.url + self._command.health)).status_code == 200
        except httpx.HTTPError:
            return False

    async def _gone(self, seconds: float) -> None:
        """Waits, and raises if the program ends meanwhile."""
        assert self._process is not None  # noqa: S101 - only used after the start
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                code = await self._process.wait()
                raise EngineGone(f"{self.name} ended with code {code}")

    async def _read(self, process: asyncio.subprocess.Process) -> None:
        assert process.stdout is not None  # noqa: S101 - it was started with a pipe
        hidden = 0
        try:
            while True:
                try:
                    line = (await process.stdout.readline()).decode("utf-8", "replace")
                except ValueError:  # longer than any line should be
                    hidden += 1
                    continue
                if not line:
                    return
                said = what_may_be_said(line) if self._ready else line.rstrip()[:500]
                hidden += said is None
                if said:
                    log.info("%s: %s", self.name, said)
        finally:
            log.info("%s: %d lines were kept back", self.name, hidden)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])
