"""Which revisions run here: the server itself, semafore, the models and the speech recogniser.

The server says it in ``maximus.ready`` and in one line of its log, so that whoever judges a running Maximus
knows what they judge. Nothing in here is a secret: of an address, only the name of the host is told.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import __version__, newer
from .settings import is_only_here

log = logging.getLogger("maximus.revisions")

#: A build names its commit here: the images take it as a build argument.
VARIABLE = "MAXIMUS_REVISION"
#: Or in this file of the package, which ``deploy/release.py`` writes.
FILE = "REVISION"
#: What a revision may look like. Anything else is not passed on.
_REVISION = re.compile(r"[0-9A-Za-z][0-9A-Za-z._+-]{0,63}")
#: Enough of a commit to compare two.
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_HERE = Path(__file__).resolve().parent
NOT_SAID = "not said"


def _git(folder: Path, *words: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603 - fixed words, and git from the PATH of whoever started the server
            ["git", "-C", str(folder), *words],  # noqa: S607
            capture_output=True, text=True, timeout=5, check=False,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _of_checkout(package: Path) -> str | None:
    """The commit of a checkout, and whether the source of the server differs from it."""
    # Only if git knows this very file: an installed package may lie inside somebody else's repository.
    if _git(package, "ls-files", "--error-unmatch", "__init__.py") is None:
        return None
    commit = _git(package, "rev-parse", "--short=12", "HEAD")
    if commit is None:
        return None
    changed = _git(package, "status", "--porcelain", "--", str(package.parent))
    return commit + "+changes" if changed else commit


def own_revision(env: Mapping[str, str] | None = None, package: Path = _HERE) -> str | None:
    """The commit that this server was built from: as the build said it, or as a checkout says it."""
    env = os.environ if env is None else env
    baked = package / FILE
    if VARIABLE in env and env[VARIABLE].strip():
        said: str | None = env[VARIABLE].strip()
    elif baked.is_file():
        said = baked.read_text("utf-8", errors="replace").strip()
    else:
        said = _of_checkout(package)
    return said if said is not None and _REVISION.fullmatch(said) else None


@dataclass(frozen=True)
class Served:
    """A model, and who serves it."""

    name: str
    provider: str

    def told(self) -> dict[str, str]:
        return {"name": self.name, "provider": self.provider}

    def __str__(self) -> str:
        return f"{self.name} at {self.provider}"


def served(name: str, url: str, *, service: str | None = None, providers: Iterable[str] = ()) -> Served:
    """Who serves a model: the name of the hosted service, or of the host in its address. Never more of it."""
    if service is not None:
        asked = ", then ".join(providers)
        return Served(name, f"{service} ({asked})" if asked else service)
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        host = ""
    if not host:
        return Served(name, NOT_SAID)
    return Served(name, "this computer" if is_only_here(host) else host)


def of_model(model: Any) -> Served:
    """For a model that nobody described: its own name, if it has one."""
    name = getattr(model, "name", None)
    return Served(name if isinstance(name, str) and name else "unnamed", NOT_SAID)


def of_speech(speech: Any) -> str | None:
    """The name of the recogniser behind a source of words."""
    if speech is None:
        return None
    name = getattr(speech, "name", None)
    return name if isinstance(name, str) and name else "unnamed"


@dataclass(frozen=True)
class Revisions:
    """Everything that runs here and has a version or a name."""

    server: str
    revision: str | None
    runtime: newer.Runtime
    model: Served
    check: Served | None = None
    speech: str | None = None

    def told(self) -> dict[str, Any]:
        """For ``revisions`` in ``maximus.ready``. ``runtime`` has a field of its own there."""
        known = {"server": self.server} | ({} if self.revision is None else {"revision": self.revision})
        return {
            **known,
            "model": self.model.told(),
            "check": self.check.told() if self.check is not None else False,
            "speech": self.speech if self.speech is not None else False,
        }

    def line(self) -> str:
        """All of it in one line, for the log."""
        runtime = self.runtime
        return (
            f"revisions: server {self.server} ({self.revision or 'revision unknown'}); "
            f"semafore {runtime.semafore}, pictures {runtime.rate} a second, "
            f"of at most {runtime.picture_bytes // 1024} KiB, "
            f"{'only what changed' if runtime.areas else 'always whole'}; "
            f"action model {self.model}; "
            f"{f'checking model {self.check}' if self.check is not None else 'no checking model'}; "
            f"{f'speech {self.speech}' if self.speech is not None else 'no speech recogniser'}"
        )

    def tell(self) -> None:
        log.info("%s", self.line())


def here(model: Served, check: Served | None = None, speech: str | None = None) -> Revisions:
    """The revisions of this server, with these models."""
    return Revisions(__version__, own_revision(), newer.runtime(), model, check, speech)


# -- reading what a server said, for a person who asks theirs: deploy/revisions.py


def _text(value: Any) -> str | None:
    """What a server said, if it is a short text. Without anything that a terminal would obey."""
    if not isinstance(value, str):
        return None
    clean = "".join(c for c in value if c.isprintable())[:120].strip()
    return clean or None


def _number(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**40 else None


def _served(value: Any) -> str:
    if value is False:
        return "none"
    if not isinstance(value, Mapping):
        return NOT_SAID
    return f"{_text(value.get('name')) or 'unnamed'} at {_text(value.get('provider')) or NOT_SAID}"


def _runtime(said: Any) -> tuple[str | None, list[str]]:
    """The line about semafore, and what is worth a warning about it."""
    if not isinstance(said, Mapping) or _text(said.get("semafore")) is None:
        return None, ["This server does not say which semafore it runs, so it is an older one."]
    name, rate, size = _text(said["semafore"]), _number(said.get("rate")), _number(said.get("bytes"))
    whole = said.get("areas") is not True
    parts = [
        f"pictures {rate} a second" if rate is not None else None,
        f"of at most {size // 1024} KiB" if size is not None else None,
        "always whole" if whole else "only what changed",
    ]
    line = f"{name}: " + ", ".join(part for part in parts if part)
    if (rate is not None and rate < newer.PICTURES_PER_SECOND) or whole:
        seen = f"{rate} picture{'' if rate == 1 else 's'} a second" if rate is not None else "fewer pictures"
        return line, [
            f"This server uses semafore {name}, which takes {seen}, "
            f"{'always whole' if whole else 'only what changed'}. Semafore "
            f"{newer.NEWER} takes {newer.PICTURES_PER_SECOND} a second, and only what changed."
        ]
    return line, []


def report(ready: Mapping[str, Any]) -> list[str]:
    """What ``maximus.ready`` says about revisions, in lines for a person. Those with ``!`` matter."""
    said, notes = ready.get("revisions"), []
    rows: list[tuple[str, str]] = []
    if isinstance(said, Mapping):
        version = _text(said.get("server")) or NOT_SAID
        rows.append(("server", f"{version} ({_text(said.get('revision')) or 'revision unknown'})"))
    else:
        notes.append(
            "This server does not say which revisions it runs, "
            "so it is older than the commit that added them."
        )
    runtime, about = _runtime(ready.get("runtime"))
    rows += [("semafore", runtime)] if runtime else []
    if isinstance(said, Mapping):
        speech = said.get("speech")
        rows += [
            ("action model", _served(said.get("model"))),
            ("checking model", _served(said.get("check"))),
            ("speech", "none" if speech is False else _text(speech) or NOT_SAID),
        ]
    if "hosted" in ready:
        rows.append(("pictures go to", _text(ready["hosted"]) or "nowhere else"))
    return [f"{name:<16} {value}" for name, value in rows] + [f"! {note}" for note in notes + about]


def compared(revision: str | None, commit: str) -> str:
    """How the revision that a server names relates to a commit."""
    if revision is None:
        return f"The revision of the server is unknown, so it cannot be compared with {commit}"
    built, _, changed = revision.lower().partition("+")
    commit = commit.strip().lower()
    if not _COMMIT.fullmatch(built) or not _COMMIT.fullmatch(commit):
        return f"The revision of the server is unknown, so it cannot be compared with {commit}"
    if not (commit.startswith(built) or built.startswith(commit)):
        return f"The server runs another commit than {commit}"
    if changed:
        return f"The server was built from {commit}, with changes that are in no commit"
    return f"The server runs the same commit as {commit}"
