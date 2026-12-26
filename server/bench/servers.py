"""Downloads, starts and stops the model servers. Each runs as a plain program, so no container is needed."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time
import tomllib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

import httpx

HERE = Path(__file__).parent
CANDIDATES = HERE / "candidates.toml"
KINDS = ("vision", "speech")
DOWNLOAD_S = 15 * 60.0  #: For one try. A download that hangs costs money too.
_REVISION = re.compile(r"[0-9a-f]{40}")


class ServerError(RuntimeError):
    """A model server could not be prepared or started."""


@dataclass(frozen=True)
class Candidate:
    """A model, and how to serve it."""

    name: str
    kind: str
    model: str  #: The name in the model hub, which is also the name that the server knows it by.
    revision: str
    precision: str
    command: tuple[str, ...]
    env: Mapping[str, str] = field(default_factory=dict)
    gpu_gb: float = 0  #: What the GPU must have at least.
    ready_minutes: float = 15
    file: str = ""  #: Only this file is needed.
    sha256: str = ""  #: Of that file.
    protocol: str = ""  #: For speech.
    languages: tuple[str, ...] = ()  #: Empty: all.
    delay_ms: int | None = None  #: Written into the model's settings, where the server has no option for it.
    download: bool = True
    asked_as: str = ""  #: The file in ``deploy/models`` that says how it has to be asked.
    hosted: str = ""  #: Its name at the hosted service, if that differs from ``model``.


def load(path: Path = CANDIDATES) -> dict[str, Candidate]:
    """The candidates by name, in the order of the run. Refuses what is not pinned."""
    content = tomllib.loads(path.read_text(encoding="utf-8"))
    found: dict[str, Candidate] = {}
    for entry in content["candidate"]:
        lists = {key: tuple(entry[key]) for key in ("command", "languages") if key in entry}
        one = Candidate(**{**entry, **lists})
        if one.kind not in KINDS:
            raise ValueError(f"{one.name}: unknown kind {one.kind}")
        if not _REVISION.fullmatch(one.revision):
            raise ValueError(f"{one.name}: the revision must be a full commit")
        if one.file and not one.sha256:
            raise ValueError(f"{one.name}: a file needs its hash")
        if one.name in found:
            raise ValueError(f"{one.name} is there twice")
        found[one.name] = one
    return found


# ---- before the timing starts ----------------------------------------------------------------------


def fetch(one: Candidate, folder: Path) -> str:
    """Downloads the weights, or finds them, and returns what ``{weights}`` stands for."""
    if not one.download:
        return ""
    hub = shutil.which("hf")
    if hub is None:
        raise ServerError("the program hf (huggingface_hub) is not installed")
    wanted = [
        hub,
        "download",
        one.model,
        *([one.file] if one.file else []),
        "--revision",
        one.revision,
        "--quiet",
    ]
    for attempt in range(3):
        with suppress(subprocess.TimeoutExpired):  # what has arrived is not downloaded again
            done = subprocess.run(  # noqa: S603
                wanted, stdout=subprocess.PIPE, text=True, check=False, timeout=DOWNLOAD_S
            )
            if done.returncode == 0:
                break
        time.sleep(5 * (attempt + 1))
    else:
        raise ServerError(f"{one.name} could not be downloaded")
    weights = Path(done.stdout.strip().splitlines()[-1])
    if one.file:
        file = weights if weights.is_file() else weights / one.file
        if _sha256(file) != one.sha256:
            raise ServerError(f"{one.file} is not the file that was pinned")
        return str(file)
    return str(weights if one.delay_ms is None else with_delay(weights, folder / one.name, one.delay_ms))


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def with_delay(weights: Path, copy: Path, delay_ms: int) -> Path:
    """The same weights with another delay. The large files are linked, and only the settings are written."""
    shutil.rmtree(copy, ignore_errors=True)
    copy.mkdir(parents=True)
    settings = json.loads((weights / "tekken.json").read_text(encoding="utf-8"))
    if "transcription_delay_ms" not in settings.get("audio", {}):
        raise ServerError("the settings of this model have no delay to change")
    changed = {**settings, "audio": {**settings["audio"], "transcription_delay_ms": delay_ms}}
    for file in weights.iterdir():
        if file.name != "tekken.json":
            (copy / file.name).symlink_to(file.resolve())
    (copy / "tekken.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
    return copy


# ---- while it runs ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Running:
    """A server that answers."""

    port: int
    started_s: float  #: How long it took until it was ready.

    @property
    def http(self) -> str:
        """The address for chat."""
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def ws(self) -> str:
        """The address for speech, without a path."""
        return f"ws://127.0.0.1:{self.port}"

    def version(self) -> str:
        """What the server says about itself."""
        try:
            answer = httpx.get(f"http://127.0.0.1:{self.port}/version", timeout=10, trust_env=False)
            return answer.text.strip()[:200] if answer.status_code == 200 else "unknown"
        except httpx.HTTPError:
            return "unknown"


def free_port() -> int:
    """A port that nobody uses."""
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])


@contextmanager
def running(one: Candidate, weights: str, log: Path, *, limit_s: float | None = None) -> Iterator[Running]:
    """Starts the server, waits until it answers, and stops it and everything it started at the end."""
    port = free_port()
    names = {"port": str(port), "weights": weights, "model": one.model, "revision": one.revision}
    command = [_filled(part, names) for part in one.command]
    # Nothing may be downloaded from here on, and nothing is reported to anybody.
    quiet = {
        "HF_HUB_OFFLINE": "1",
        "VLLM_NO_USAGE_STATS": "1",
        "DO_NOT_TRACK": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
    }
    log.parent.mkdir(parents=True, exist_ok=True)
    stop_leftovers(log.parent)
    began = time.monotonic()
    with log.open("ab") as out:
        try:
            process = subprocess.Popen(  # noqa: S603
                command, env={**os.environ, **quiet, **one.env}, stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, start_new_session=True,
            )  # fmt: skip
        except OSError as error:
            raise ServerError(f"{command[0]} could not be started: {type(error).__name__}") from None
    note = log.with_suffix(".pid")
    note.write_text(f"{process.pid} {port}", encoding="utf-8")
    try:
        limit = min(one.ready_minutes * 60, limit_s if limit_s is not None else float("inf"))
        _wait_until_ready(process, port, limit, log)
        yield Running(port, round(time.monotonic() - began, 1))
    finally:
        stop(process)
        note.unlink(missing_ok=True)


def stop_leftovers(folder: Path) -> None:
    """Stops servers of a run that was killed. They would keep the GPU's memory."""
    for note in folder.glob("*.pid"):
        pid, port = note.read_text(encoding="utf-8").split()
        # The number may belong to another program by now, so its command must name the port too.
        if port in _command(int(pid)):
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(int(pid), signal.SIGKILL)
            wait_for_free_gpu()
        note.unlink(missing_ok=True)


def _command(pid: int) -> list[str]:
    """The words of a running program's command, or nothing."""
    listed = Path(f"/proc/{pid}/cmdline")  # images for servers often have no ps
    if listed.parent.parent.is_dir():
        return listed.read_text(encoding="utf-8").split("\0") if listed.exists() else []
    asked = subprocess.run(  # noqa: S603
        ["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return asked.stdout.split()


def _filled(part: str, names: Mapping[str, str]) -> str:
    """Only the known names are filled in. JSON in a command keeps its braces."""
    return re.sub(r"\{(port|weights|model|revision)\}", lambda found: names[found[1]], part)


def _wait_until_ready(process: subprocess.Popen[bytes], port: int, limit: float, log: Path) -> None:
    end = time.monotonic() + limit
    with httpx.Client(trust_env=False, timeout=5) as http:
        while time.monotonic() < end:
            if process.poll() is not None:
                raise ServerError(
                    f"the server ended with {process.returncode}. The last lines of {log.name}:\n{tail(log)}"
                )
            with suppress(httpx.HTTPError):
                if http.get(f"http://127.0.0.1:{port}/health").status_code == 200:
                    return
            time.sleep(0.25)
    raise ServerError(
        f"the server was not ready after {limit / 60:.0f} minutes. See {log.name}:\n{tail(log)}"
    )


def tail(log: Path, lines: int = 15) -> str:
    """The end of a log."""
    return "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])


def stop(
    process: subprocess.Popen[bytes], patience: float = 20.0, free: Callable[[], None] | None = None
) -> None:
    """Ends the program and all it started, politely first. Then the GPU must be free for the next one."""
    for number in (signal.SIGTERM, signal.SIGKILL):
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, number)
        try:
            process.wait(patience)
        except subprocess.TimeoutExpired:
            continue
        # Its children may outlive it, and they hold the GPU's memory.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        break
    (free or wait_for_free_gpu)()


# ---- the hardware ----------------------------------------------------------------------------------


def _ask_gpu(*wanted: str) -> list[list[str]]:
    program = shutil.which("nvidia-smi")
    if program is None:
        return []
    try:
        done = subprocess.run(  # noqa: S603
            [program, f"--query-gpu={','.join(wanted)}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, check=False, timeout=30,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return []
    return [[cell.strip() for cell in line.split(",")] for line in done.stdout.splitlines() if line.strip()]


def gpu() -> tuple[str, float]:
    """The name of the machine's GPU for the results, and its memory in GB."""
    found = _ask_gpu("name", "memory.total", "driver_version")
    if not found:
        return "no GPU", 0.0
    name, memory, driver = found[0]
    size = float(memory) * 1024 * 1024 / 1e9
    return f"{len(found)}x {name} {size:.0f} GB, driver {driver}", size


def wait_for_free_gpu(limit: float = 60.0) -> None:
    """Waits until the memory is given back. The next server would not find enough otherwise."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        used = [float(row[0]) for row in _ask_gpu("memory.used")]
        if all(mib < 2048 for mib in used):
            return
        time.sleep(1)
