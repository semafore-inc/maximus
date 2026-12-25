"""Copies of the hosted server, as real programs or as containers, and everything that they leave behind."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import sys
import tempfile
from base64 import b64encode
from pathlib import Path

import httpx

HERE = Path(__file__).parent
SETTINGS = {
    "MAXIMUS_ENTRY": "semafore",
    "MAXIMUS_HOSTED_MODEL": "rehearsal",
    "MAXIMUS_WEIGHTS": "/none",
    "MAXIMUS_STOP_SECONDS": "4.5",
}
HOSTED = ("maximus_hosting",)
ALONE = ("maximus_server", "--demo")
#: With a hosted model. In a container the made-up service runs beside the server, on this port.
BESIDE = 9100
SECRET = "/run/semaphore/secrets/model-key"
BARE = {"SEMAFORE_HOST": "0.0.0.0", "MAXIMUS_ALLOW_EVERYONE": "yes"}  # noqa: S104 - only its own port is open


class Running:
    """One copy. ``said`` is all that it has printed."""

    def __init__(self, process: asyncio.subprocess.Process, port: int, folder: Path, container: str | None) -> None:
        self.port = port
        self.folder = folder
        self.said = b""
        self._process = process
        self._container = container
        self._reading = asyncio.create_task(self._read())

    @property
    def runs(self) -> bool:
        """Whether it has not ended yet."""
        return self._process.returncode is None

    async def _read(self) -> None:
        assert self._process.stdout is not None  # noqa: S101 - it was started with a pipe
        while data := await self._process.stdout.read(4096):
            self.said += data

    async def ready(self, seconds: float = 60) -> None:
        """Waits for ``/health`` to say 200, as a platform does."""
        async with httpx.AsyncClient(trust_env=False) as http, asyncio.timeout(seconds):
            while True:
                try:
                    if (await http.get(f"http://127.0.0.1:{self.port}/health")).status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                if self._process.returncode is not None:
                    raise RuntimeError(f"a copy ended at once: {self.said.decode()[-2000:]}")
                await asyncio.sleep(0.05)

    def ask_to_stop(self) -> None:
        """What a platform does first."""
        self._process.send_signal(signal.SIGTERM)  # docker run passes it on

    async def stopped(self, seconds: float) -> int:
        """Waits for the end. A platform cuts the program off after ``seconds``."""
        async with asyncio.timeout(seconds):
            code = await self._process.wait()
            await self._reading
        return code

    async def left_in_container(self) -> bytes:
        """What a container has written to the places where it can write, while it runs."""
        if self._container is None:
            return b""
        words = ("exec", self._container, "sh", "-c", "find /tmp /dev/shm -type f -exec cat {} + 2>/dev/null; true")
        find = await asyncio.create_subprocess_exec("docker", *words, stdout=asyncio.subprocess.PIPE)
        return (await find.communicate())[0]


class Copies:
    """Starts copies, and removes all of them at the end."""

    def __init__(self, image: str | None) -> None:
        self._image = image
        self._folder = Path(tempfile.mkdtemp(prefix="maximus-rehearsal-"))
        self.all: list[Running] = []

    @property
    def in_containers(self) -> bool:
        """Whether the copies run in containers."""
        return self._image is not None

    async def start(self, *, bare: bool = False, key: str = "", **settings: str) -> Running:
        """One more copy. It is not ready yet. A ``bare`` one is the live server alone, without anything of ours.

        With a ``key``, the model is a hosted one. The key comes as a file, as from a platform.
        """
        folder = self._folder / str(len(self.all))
        folder.mkdir()
        port = await _free_port()
        env = {**SETTINGS, **settings}
        if key:
            (folder / "model-key").write_text(key)
            (folder / "model-key").chmod(0o644)  # in a container, another user reads it
            env["MAXIMUS_MODEL_KEY_FILE"] = SECRET if self._image else str(folder / "model-key")
        container = f"{self._folder.name}-{len(self.all)}" if self._image else None
        words, own = self._program(BARE if bare else env, port, folder, container, HOSTED if not bare else ALONE)
        process = await asyncio.create_subprocess_exec(
            *words, env=own, cwd=folder, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        self.all.append(Running(process, port, folder, container))
        return self.all[-1]

    def _program(
        self, env: dict[str, str], port: int, folder: Path, container: str | None, module: tuple[str, ...]
    ) -> tuple[list[str], dict[str, str]]:
        if self._image and container:
            # As strict as the profile that app.json asks for, with the network open only for the one port.
            limits = ["--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL", "--user", "65532:65532"]  # noqa: S108
            limits += ["--security-opt", "no-new-privileges", "--memory", "2g", "--pids-limit", "512"]
            given = [word for name, value in env.items() for word in ("--env", f"{name}={value}")]
            words = ["docker", "run", "--rm", "--init", "--name", container, *limits, *given]
            words += ["--publish", f"127.0.0.1:{port}:8765"]
            command = ["python3", "-m", *module]
            if "MAXIMUS_MODEL_KEY_FILE" in env:
                words += ["--volume", f"{folder / 'model-key'}:{SECRET}:ro"]
                made_up = f"--port {BESIDE} --model {env['MAXIMUS_MODEL']} --provider {env['MAXIMUS_MODEL_PROVIDER']}"
                beside = f"python3 -m maximus_server.testing.service {made_up}"
                command = ["sh", "-c", f"{beside} & exec {' '.join(command)}"]
            return [*words, self._image, *command], dict(os.environ)
        path = os.pathsep.join((str(HERE / "bin"), "/usr/bin", "/bin"))
        places = {"HOME": str(folder), "TMPDIR": str(folder), "PATH": path}
        own = {"PORT": str(port), "MAXIMUS_LISTEN": "127.0.0.1", "MAXIMUS_MODELS": str(HERE / "models")}
        code = {"PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "PYTHONDONTWRITEBYTECODE": "1"}
        return [sys.executable, "-m", *module], {**places, **own, **code, **env}

    def traces(self, secrets: tuple[bytes, ...]) -> list[str]:
        """Where one of ``secrets`` was printed or written, in plain or as base64."""
        looked_for = [form for secret in secrets for form in _forms(secret)]
        found = [f"output of copy {n}" for n, copy in enumerate(self.all) if _holds(copy.said, looked_for)]
        files = [file for file in self._folder.rglob("*") if file.is_file()]
        return found + [str(file) for file in files if _holds(file.read_bytes(), looked_for)]

    async def close(self) -> None:
        """Ends every copy that still runs, and removes what they wrote."""
        for copy in self.all:
            if copy._process.returncode is None:
                copy.ask_to_stop()
        for copy in self.all:
            try:
                await copy.stopped(8)
            except TimeoutError:
                copy._process.kill()
        shutil.rmtree(self._folder)


def _forms(secret: bytes) -> list[bytes]:
    """How it looks in a file: as it is, and inside base64 at each of the three places where it can begin."""
    shifted = [b64encode(b"\0" * shift + secret)[(4 if shift else 0) : -4] for shift in range(3)]
    return [secret, *shifted]


def _holds(data: bytes, looked_for: list[bytes]) -> bool:
    return any(form in data for form in looked_for)


async def _free_port() -> int:
    server = await asyncio.start_server(lambda *_: None, "127.0.0.1", 0)
    port: int = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    return port
