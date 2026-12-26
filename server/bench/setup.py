"""Everything that has to be known about a run for its numbers to mean something later."""

from __future__ import annotations

import hashlib
import platform
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from maximus_server.models.profile import Profile
from maximus_server.prompt import ACTION_PROMPT, CHECK_PROMPT
from maximus_server.runtime import Options

from .cases import CASES, Case
from .world import draw

HERE = Path(__file__).parent
_REVISION = re.compile(r"[0-9a-f]{40}")


class Unfit(ValueError):
    """The run would not be repeatable, or the server is not the one that was named."""


def common(repeats: int, cases: Sequence[Case] = CASES) -> dict[str, Any]:
    """What applies to every run."""
    return {
        "cases": [c.name for c in cases],
        "maximus": _commit(),
        "cases_hash": _cases_hash(),
        "prompt_hash": _hash((ACTION_PROMPT + CHECK_PROMPT).encode()),
        "repeats": repeats,
        "options": asdict(Options()),
        "versions": {
            "python": platform.python_version(),
            "semafore": version("semafore"),
            "httpx": version("httpx"),
            "pillow": version("pillow"),
        },
        "client": f"{platform.system()} {platform.machine()}",
    }


def fake(name: str, repeats: int, cases: Sequence[Case] = CASES) -> dict[str, Any]:
    """A run against a fake model, on a clock that jumps ahead."""
    return {
        **common(repeats, cases),
        "name": f"fake {name}",
        "fake": True,
        "model": f"fake-{name}",
        "clock": "virtual",
    }


def real(
    facts: Mapping[str, str], repeats: int, profile: Profile, cases: Sequence[Case] = CASES
) -> dict[str, Any]:
    """A run against a model server. Refuses one that could not be repeated."""
    missing = [k for k in ("model", "revision", "precision", "hardware", "server") if not facts.get(k)]
    if missing:
        raise Unfit(f"a real run needs {', '.join(missing)}")
    if not _REVISION.fullmatch(facts["revision"]):
        raise Unfit("revision must be the full 40-character commit of the model repository")
    return {
        **common(repeats, cases),
        **facts,
        "name": facts["model"].rsplit("/", 1)[-1],
        "fake": False,
        "clock": "real",
        "sampling": {"temperature": profile.temperature, **profile.request},
        "asked": {"places": profile.places, "held": profile.held, "think_tokens": profile.think_tokens},
    }


def ask_server(
    base_url: str,
    model: str,
    key: str | None,
    transport: httpx.BaseTransport | None = None,
    *,
    other: bool = False,
) -> str:
    """The version of the vLLM server. Checks that it serves the model that was named.

    ``other``: it need not be vLLM. Then it may have no version.
    """
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    root = urlunsplit((*urlsplit(base_url)[:2], "/version", "", ""))
    try:
        with httpx.Client(headers=headers, timeout=10, trust_env=False) as http:
            listed = http.get(f"{base_url.rstrip('/')}/models").raise_for_status().json()
            answer = http.get(root)
        names = {entry["id"] for entry in listed["data"]}
        if other and answer.status_code != 200:
            running = "unknown"
        else:
            running = f"vllm {answer.raise_for_status().json()['version']}"
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise Unfit(f"the model server could not be asked what it runs: {type(error).__name__}") from None
    if model not in names:
        raise Unfit("the model server does not serve this model")
    return running


def _commit() -> str:
    def git(*args: str) -> str:
        done = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=HERE, capture_output=True, text=True, check=True, timeout=10,
        )  # fmt: skip
        return done.stdout.strip()

    try:
        changed = git("status", "--porcelain", "--", "..")
        return git("rev-parse", "HEAD") + (" with changes" if changed else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _cases_hash() -> str:
    """Covers what the cases say and the pixels a model sees, which also depend on the drawing library."""
    parts = [(HERE / name).read_bytes() for name in ("cases.py", "world.py", "device.py", "run.py")]
    return _hash(b"".join([*parts, *(draw(c.app, c.start) for c in CASES)]))


#: These start, stop, show or judge. They do not change what is measured.
AROUND = (
    "__main__.py",
    "commands.py",
    "decide.py",
    "gate.py",
    "guard.py",
    "rehearse.py",
    "report.py",
    "scores.py",
    "servers.py",
    "speed.py",
)


def test_hash() -> str:
    """Covers what measures. When it changes, the numbers before and after do not belong together."""
    files = [p for p in sorted(HERE.rglob("*.py")) if "tests" not in p.relative_to(HERE).parts]
    return _hash(b"".join(p.read_bytes() for p in files if p.name not in AROUND))


def _hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:16]
