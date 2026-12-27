"""Which semafore runs, and what it lets through: the lock files, the code and what the server tells agree."""

import asyncio
import logging
import re
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest
from packaging.specifiers import SpecifierSet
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
