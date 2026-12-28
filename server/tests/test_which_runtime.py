"""Which semafore runs, and what it lets through: the lock files, the code and what the server tells agree."""

import asyncio
import logging
import re
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest
from packaging.specifiers import SpecifierSet
from packaging.version import Version
from stage import Stage
from test_end_to_end import device, serve

from maximus_server import messages as m
from maximus_server import newer
from maximus_server.seeing import Frame, Frames
from maximus_server.testing.virtual import run_virtual

SERVER = Path(__file__).parents[1]
LOCKS = (
    "requirements.lock",
    "requirements-dev.lock",
    "deploy/requirements.lock",
    "deploy/requirements-dev.lock",
)
PIN = re.compile(r"^semafore==(\S+) \\\n((?:    --hash=sha256:[0-9a-f]{64}(?: \\)?\n)+)", re.MULTILINE)
CLICK = 'click 500 500 button "Bar"\n'


def locked(name: str) -> str:
    [(found, _)] = PIN.findall((SERVER / name).read_text())
    return found


# -- the lock files


@pytest.mark.parametrize("name", LOCKS)
def test_each_lock_file_names_the_semafore_that_the_code_expects(name):
    assert locked(name) == newer.LOCKED, (
        f"{name} installs semafore {locked(name)}, and newer.py expects {newer.LOCKED}. "
        "Raise all four lock files together, then LOCKED and FROM_LOCKS in newer.py."
    )


def test_the_locked_semafore_is_one_that_the_server_allows():
    wanted = tomllib.loads((SERVER / "pyproject.toml").read_text())["project"]["dependencies"]
    [ours] = [line for line in wanted if line.startswith("semafore")]
    [hosted] = [
        line
        for line in (SERVER / "deploy/requirements.in").read_text().splitlines()
        if line.startswith("semafore")
    ]
    assert ours == hosted
    assert newer.LOCKED in SpecifierSet(ours.removeprefix("semafore"))


def test_a_build_from_the_locks_gets_what_the_code_says_it_gets():
    """With the locked semafore, as in CI and in the image. With any other one, it has to be a newer one."""
    found = newer.runtime()
    assert found.semafore == version("semafore")
    if found.semafore == newer.LOCKED:
        assert found == newer.FROM_LOCKS
    else:
        assert found.rate == newer.PICTURES_PER_SECOND
        assert found.picture_bytes == newer.PICTURE_BYTES


def test_what_the_locks_give_is_not_more_than_the_code_asks_for():
    assert newer.FROM_LOCKS.semafore == newer.LOCKED
    assert 1 <= newer.FROM_LOCKS.rate <= newer.PICTURES_PER_SECOND
    assert 0 < newer.FROM_LOCKS.picture_bytes <= newer.PICTURE_BYTES


# -- the lock files, the code and the documents say the same


def test_the_newer_semafore_is_one_that_the_server_allows_and_that_no_lock_names_yet():
    wanted = tomllib.loads((SERVER / "pyproject.toml").read_text())["project"]["dependencies"]
    [ours] = [line for line in wanted if line.startswith("semafore")]
    assert newer.NEWER in SpecifierSet(ours.removeprefix("semafore")), (
        f"newer.py says that the server is written for semafore {newer.NEWER}, "
        f"but pyproject.toml does not allow it: {ours}"
    )
    assert Version(newer.LOCKED) <= Version(newer.NEWER)


def test_the_newer_semafore_gives_everything_that_the_code_asks_for():
    """Only where it is installed, from a file: see deploy/README.md. With the locked one, the test above holds."""
    found = newer.runtime()
    if Version(found.semafore) < Version(newer.NEWER):
        pytest.skip(f"semafore {found.semafore} is installed, as the lock files name it")
    full = newer.Runtime(
        found.semafore, newer.PICTURES_PER_SECOND, newer.PICTURE_BYTES, areas=True, live_speech=True
    )
    assert found == full, (
        f"semafore {found.semafore} is installed, and newer.py says that {newer.NEWER} gives everything. "
        "Raise NEWER in newer.py to the first semafore that does, and the documents with it."
    )


def in_words(runtime: newer.Runtime) -> str:
    return (
        f"semafore {runtime.semafore}: pictures {runtime.rate} a second, "
        f"of at most {runtime.picture_bytes // 1024} KiB, {'only what changed' if runtime.areas else 'always whole'}"
    )


def test_the_deploy_document_says_what_a_build_gets():
    text = " ".join((SERVER / "deploy/README.md").read_text().split())
    full = newer.Runtime(
        newer.NEWER, newer.PICTURES_PER_SECOND, newer.PICTURE_BYTES, areas=True, live_speech=True
    )
    for start, runtime in (
        ("A build from the lock files gets", newer.FROM_LOCKS),
        ("The server is written for", full),
    ):
        sentence = f"{start} **{in_words(runtime)}**"
        assert sentence in text, (
            f"deploy/README.md has to say, under 'Which semafore a build gets': {sentence}. "
            "The lock files and newer.py say so. If one of them changed, change the document with it."
        )
    if newer.LOCKED == newer.NEWER:
        return
    assert "is not on the package index" in text, (
        f"the lock files name semafore {newer.LOCKED} and the server is written for {newer.NEWER}, "
        "so deploy/README.md has to say how a build gets the newer one"
    )


#: Every document that names a release of semafore.
DOCUMENTS = (
    "README.md",
    "SELF_HOSTING.md",
    "deploy/README.md",
    "../README.md",
    "../contract/README.md",
    "../mac/README.md",
)
NAMED = re.compile(r"semafore(?:==|-| |\*\* )(\d+\.\d+\.\d+)", re.IGNORECASE)


@pytest.mark.parametrize("name", DOCUMENTS)
def test_a_document_names_no_other_semafore_than_the_code_and_the_locks(name):
    known = {newer.LOCKED, newer.NEWER}
    other = sorted(set(NAMED.findall((SERVER / name).read_text())) - known)
    assert not other, (
        f"{name} names semafore {', '.join(other)}. The lock files install {newer.LOCKED} and the server is "
        f"written for {newer.NEWER} (LOCKED and NEWER in newer.py). Change the document, or those two."
    )


def test_the_documents_that_explain_the_runtime_name_both():
    for name in ("README.md", "deploy/README.md"):
        named = set(NAMED.findall((SERVER / name).read_text()))
        assert {newer.LOCKED, newer.NEWER} <= named, (
            f"{name} has to name the locked semafore and the newer one"
        )


# -- what the server tells


def test_the_runtime_says_the_same_as_the_rate_that_the_app_gets():
    found = newer.runtime()
    assert found.rate == newer.RATE
    assert found.areas == newer.HAS_AREAS
    assert found.live_speech == newer.HAS_LIVE_SPEECH
    assert (found.picture_bytes == newer.PICTURE_BYTES) == newer.HAS_LIMITS


def test_ready_names_the_runtime():
    older = newer.Runtime("0.1.1", 1, 256 * 1024, areas=False, live_speech=False)
    ready = m.ready_message(3, "token", False, voice=False, rate=1, runtime=older.told())
    assert ready["runtime"] == {"semafore": "0.1.1", "rate": 1, "bytes": 262144, "areas": False}
    assert "runtime" not in m.ready_message(3, "token", False, voice=False, rate=1)


def test_a_device_is_told_which_runtime_it_talks_to():
    server, _ = serve([])

    async def scene(url):
        async with device(url) as d:
            return (await d.until(m.READY))[0]

    with server as url:
        ready = asyncio.run(scene(url))
    assert ready["runtime"] == newer.runtime().told()
    assert ready["runtime"]["rate"] == ready["rate"]


def test_the_log_says_once_which_runtime_was_started(caplog):
    caplog.set_level(logging.INFO, "maximus")
    serve([])
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("semafore ")]
    found = newer.runtime()
    assert f"semafore {found.semafore}: " in line
    assert f"{found.rate} a second" in line
    assert f"{found.picture_bytes // 1024} KiB" in line


# -- how old the picture was


def test_how_long_ago_the_newest_picture_came():
    frames = Frames()
    assert frames.age(5.0) is None
    frames.add(Frame(1, 0, 1, "image/png", b"p"), now=2.0)
    frames.add(Frame(2, 0, 1, "image/png", b"p"), now=3.5)
    assert frames.age(5.0) == 1.5


def test_a_request_says_how_old_the_picture_was_when_the_model_was_asked(caplog):
    caplog.set_level(logging.INFO, "maximus.speed")

    async def main():
        s = Stage([CLICK, "done"])
        s.show()
        await asyncio.sleep(2.5)
        await s.say("click the bar")
        await asyncio.sleep(120)
        return s

    s = run_virtual(main())
    [line] = [r.getMessage() for r in caplog.records if r.name == "maximus.speed"]
    assert re.search(r", picture age 2[5-9]\d\d ms$", line), line
    assert re.search(r", picture age 2[5-9]\d\d ms \(slowest 2[5-9]\d\d ms\)$", s.session.speeds())
