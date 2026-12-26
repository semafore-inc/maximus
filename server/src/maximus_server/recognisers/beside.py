"""A recogniser on this computer that the server starts itself, and that ends with the server.

``PORT`` tells the program where to listen, on ``127.0.0.1`` only. ``MAXIMUS_SPEECH_KEY`` tells it which key
to ask for, which keeps out the programs of other people on this computer. From then on it is like any other
recogniser with an address. It answers ``GET /health`` with 200 once it can hear.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple

import httpx

from . import RecogniserError, peer

log = logging.getLogger("maximus.recogniser")

#: To load its model. That took less than 1 s for Nemotron on a Mac, and longer the very first time.
START_SECONDS = 60.0
#: One that ends sooner than this after its start may do so again. So the next start waits longer each time.
LIVED_SECONDS = 10.0
PAUSES_S = (0.5, 1.0, 2.0, 5.0, 15.0, 30.0)
#: How many sentences in a row may stay without an answer before it is started anew, which takes about 1 s.
MOST_STUCK = 2
LOOK_S = 0.05
#: For a new start to take a connection. One that says it can hear does so at once.
CHECK_SECONDS = 3.0
#: All that the program gets of our environment. Keys are none of its business.
PASSED_ON = ("HOME", "LANG", "PATH", "TMPDIR", "USER", "MAXIMUS_VOICE_FOLDER")
_LEASH = Path(__file__).with_name("leash.py")


class Door(NamedTuple):
    """Where one start of the program can be reached, and with which key. The next start has another one."""

    port: int
    key: str

    @property
    def url(self) -> str:
        """As ``MAXIMUS_SPEECH_URL``."""
        return f"http://127.0.0.1:{self.port}/v1"


class Beside:
    """The program. It is started again if it ends, if it does not start, and if it hangs."""

    def __init__(self, path: Path) -> None:
        """Starts it, and does not wait for it: people can type at once."""
        self._path = path
        self._door: Door | None = None
        self._over, self._can_hear = threading.Event(), threading.Event()
        self._lock = threading.Lock()  # nothing may be started once it is over
        self._process: subprocess.Popen[bytes] | None = None
        self._stuck = 0  # how many sentences in a row it has left without an answer
        self.trouble: str | None = None  #: Why the last start failed, until one works.
        threading.Thread(target=self._keep, name="recogniser", daemon=True).start()

    def close(self) -> None:
        """Ends it."""
        with self._lock:
            self._over.set()
            self._can_hear.clear()
            # The leash ends the program when its input ends.
            if self._process is not None and self._process.stdin is not None:
                self._process.stdin.close()

    async def ready(self) -> Door:
        """Waits while it starts, and says where it is. Raises :class:`RecogniserError` if it cannot start.

        What a person says meanwhile is kept, so the first sentence is heard too.
        """
        while True:
            with self._lock:
                if self._can_hear.is_set() and self._door is not None:
                    return self._door
            if self._over.is_set() or self.trouble is not None:
                raise RecogniserError(self.trouble or "the recogniser on this computer was ended")
            await asyncio.sleep(LOOK_S)

    def holds(self, door: Door, ours: int) -> bool:
        """Whether it is this program that answers on a connection from our port ``ours``, and no other.

        If not, another one has joined it on its port, and has seen the key. So this start is given up.
        """
        with self._lock:
            process = self._process
            if process is None or door != self._door:
                return False
        if peer.holds(process.pid, door.port, ours):
            return True
        self.give_up(door)
        return False

    def was_heard(self) -> None:
        """It has finished a sentence."""
        self._stuck = 0

    def was_stuck(self) -> None:
        """It was there, and left a sentence without an answer. Ends it if that happens again and again."""
        self._stuck += 1
        if self._stuck >= MOST_STUCK:
            log.warning("the recogniser hangs, so it is ended")
            self._stuck = 0
            self.give_up(self._door)

    def give_up(self, door: Door | None) -> None:
        """Ends the program behind this door. The next one gets another key and another port."""
        with self._lock:
            if door == self._door and self._can_hear.is_set():  # or it has ended already
                self._can_hear.clear()  # so that nobody goes there any more
                self._kill()

    def _keep(self) -> None:
        """Starts it, and again each time that it has ended."""
        short = 0  # how many lives in a row were
        while True:
            began = time.monotonic()
            self.trouble = self._live()
            self._can_hear.clear()
            if self._over.is_set():
                return
            log.warning("%s, so it is started again", self.trouble or "the recogniser ended")
            short = short + 1 if self.trouble or time.monotonic() - began < LIVED_SECONDS else 0
            if self._over.wait(PAUSES_S[min(short, len(PAUSES_S)) - 1] if short else 0):
                return

    def _live(self) -> str | None:
        """One life of it, from its start to its end. The answer is why it could never hear, if so."""
        with self._lock:
            if self._over.is_set():
                return None
            try:
                door = self._door = Door(_free_port(), secrets.token_urlsafe(24))
                process = self._process = self._start(door)
            except OSError as error:
                return f"the recogniser on this computer cannot be started: {type(error).__name__}"
        trouble = self._wait(process, door)
        if trouble is None:
            self.trouble, self._stuck = None, 0
            self._can_hear.set()
            process.wait()
        self._kill()  # mostly, nothing is left
        process.wait()
        return trouble

    def _start(self, door: Door) -> subprocess.Popen[bytes]:
        env = {name: os.environ[name] for name in PASSED_ON if name in os.environ}
        return subprocess.Popen(  # noqa: S603
            [sys.executable, "-I", str(_LEASH), str(self._path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            env={**env, "PORT": str(door.port), "MAXIMUS_SPEECH_KEY": door.key},
            start_new_session=True,  # Control-C is for the server, and this ends with it
        )

    def _wait(self, process: subprocess.Popen[bytes], door: Door) -> str | None:
        """Waits until it can hear. The answer is why it cannot, if so."""
        until = time.monotonic() + START_SECONDS
        with httpx.Client(trust_env=False, timeout=1.0) as client:
            while time.monotonic() < until:
                if process.poll() is not None:
                    return "the recogniser on this computer ended at once"
                try:
                    if client.get(f"http://127.0.0.1:{door.port}/health").status_code == httpx.codes.OK:
                        return self._check(process, door)
                except httpx.HTTPError:
                    pass  # it does not listen yet
                time.sleep(LOOK_S)
        return "the recogniser on this computer took too long to start"

    def _check(self, process: subprocess.Popen[bytes], door: Door) -> str | None:
        """Whether it is this program that listens there. The answer is why nobody can be heard, if not.

        Without this, only the next sentence would find out, and be lost. Nothing is said on the connection.
        """
        until = time.monotonic() + CHECK_SECONDS
        with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", door.port), 1.0) as probe:
            while time.monotonic() < until and process.poll() is None:
                if peer.holds(process.pid, door.port, probe.getsockname()[1]):
                    return None
                time.sleep(LOOK_S)
        if process.poll() is not None:
            return "the recogniser on this computer ended at once"
        return "another program answers in the place of the recogniser on this computer"

    def _kill(self) -> None:
        """Ends the leash and everything on it, now."""
        if self._process is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._process.pid, signal.SIGKILL)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port
