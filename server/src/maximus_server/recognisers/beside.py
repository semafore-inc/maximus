"""A recogniser on this computer that the server starts itself, and that ends with the server.

``PORT`` tells the program where to listen, on ``127.0.0.1`` only. ``MAXIMUS_SPEECH_KEY`` tells it which key
to ask for, which keeps out the programs of other people on this computer. From then on it is like any other
recogniser with an address. It answers ``GET /health`` with 200 once it can hear.
"""

from __future__ import annotations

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

import httpx

from . import RecogniserError, peer

log = logging.getLogger("maximus.recogniser")

#: To load its model. That took less than 1 s for Nemotron on a Mac, and longer the very first time.
START_SECONDS = 60.0
#: One that ends sooner than this after its start may do so again. So the next start waits longer each time.
LIVED_SECONDS = 10.0
PAUSES_S = (0.5, 1.0, 2.0, 5.0, 15.0, 30.0)
#: All that the program gets of our environment. Keys are none of its business.
PASSED_ON = ("HOME", "LANG", "PATH", "TMPDIR", "USER", "MAXIMUS_VOICE_FOLDER")
_LEASH = Path(__file__).with_name("leash.py")


class Beside:
    """The program. It is started again if it ends by itself."""

    def __init__(self, path: Path, *, start_seconds: float = START_SECONDS) -> None:
        """Starts it, and waits until it can hear. Raises :class:`RecogniserError` if it cannot."""
        self._path, self._port, self.key = path, _free_port(), secrets.token_urlsafe(24)
        self.url = f"http://127.0.0.1:{self._port}/v1"
        self._over = threading.Event()
        self._lock = threading.Lock()  # nothing may be started once it is over
        self._process = self._start()
        try:
            self._wait(start_seconds)
        except RecogniserError:
            self.close()
            raise
        threading.Thread(target=self._watch, name="recogniser", daemon=True).start()

    def close(self) -> None:
        """Ends it."""
        with self._lock:
            self._over.set()
            self._let_go()

    def holds(self, ours: int) -> bool:
        """Whether it is this program that answers on a connection from our port ``ours``, and no other."""
        return peer.holds(self._process.pid, self._port, ours)

    def _let_go(self) -> None:
        """The leash ends the program when its input ends."""
        if self._process.stdin is not None:
            self._process.stdin.close()

    def _start(self) -> subprocess.Popen[bytes]:
        self._began = time.monotonic()
        env = {name: os.environ[name] for name in PASSED_ON if name in os.environ}
        return subprocess.Popen(  # noqa: S603
            [sys.executable, "-I", str(_LEASH), str(self._path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            env={**env, "PORT": str(self._port), "MAXIMUS_SPEECH_KEY": self.key},
            start_new_session=True,  # Control-C is for the server, and this ends with it
        )

    def _wait(self, seconds: float) -> None:
        until = time.monotonic() + seconds
        with httpx.Client(trust_env=False, timeout=1.0) as client:
            while time.monotonic() < until:
                if self._process.poll() is not None:
                    raise RecogniserError("the recogniser on this computer ended at once")
                try:
                    if client.get(f"http://127.0.0.1:{self._port}/health").status_code == httpx.codes.OK:
                        return
                except httpx.HTTPError:
                    pass  # it does not listen yet
                time.sleep(0.05)
        raise RecogniserError("the recogniser on this computer took too long to start")

    def _watch(self) -> None:
        short = 0  # how many lives in a row were
        while True:
            self._process.wait()
            with contextlib.suppress(ProcessLookupError, PermissionError):  # mostly, nothing is left
                os.killpg(self._process.pid, signal.SIGKILL)
            short = short + 1 if time.monotonic() - self._began < LIVED_SECONDS else 0
            if self._over.wait(PAUSES_S[min(short, len(PAUSES_S)) - 1] if short else 0):
                return
            log.warning("the recogniser ended, so it is started again")
            with self._lock:
                if self._over.is_set():
                    return
                self._process = self._start()
            try:
                self._wait(START_SECONDS)
            except RecogniserError as error:
                log.warning("%s", error)
                self._let_go()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port
