# mypy: ignore-errors
import contextlib
import os
import shlex
import signal
import sys
import time

import pytest

from bench import guard


@pytest.fixture
def started():
    pids = []
    yield pids
    for pid in pids:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGKILL)


def test_the_money_can_end_sooner_than_the_time():
    assert guard.minutes_for(240, None, None) == 240
    assert guard.minutes_for(240, 10, 5) == 120
    assert guard.minutes_for(60, 10, 5) == 60


@pytest.mark.parametrize(
    "wrong",
    [
        (0, None, None),
        (-1, None, None),
        (9999, None, None),
        (60, 5, None),
        (60, None, 5),
        (60, 0, 5),
        (60, 5, 0),
    ],
)
def test_limits_that_make_no_sense_are_refused(wrong):
    with pytest.raises(guard.Unguarded):
        guard.minutes_for(*wrong)


def touch(path):
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(f'open({str(path)!r}, chr(97)).write(chr(120))')}"


def wait_for(path, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists() and path.read_text():
            return True
        time.sleep(0.05)
    return False


def test_the_machine_is_ended_at_its_time_and_not_before(tmp_path, started):
    ended = tmp_path / "ended"
    found = guard.start(tmp_path, 1.5 / 60, [touch(ended)])
    started.append(found.pid)
    assert guard.find(tmp_path) == found
    assert not ended.exists()
    assert wait_for(ended)
    assert time.time() >= found.ends


def test_the_guard_does_not_belong_to_the_program_that_started_it(tmp_path, started):
    """So neither Ctrl+C nor a closed terminal nor a crash ends it."""
    found = guard.start(tmp_path, 5, ["true"])
    started.append(found.pid)
    assert os.getpgid(found.pid) == found.pid != os.getpgid(0)
    assert os.getsid(found.pid) != os.getsid(0)


def test_the_time_cannot_be_made_longer(tmp_path, started):
    first = guard.start(tmp_path, 5, ["true"])
    started.append(first.pid)
    with pytest.raises(guard.Unguarded, match="runs already"):
        guard.start(tmp_path, 500, ["true"])
    assert guard.find(tmp_path) == first


def test_the_next_command_is_tried_when_one_fails(tmp_path, monkeypatch):
    asked = []

    class Enough(Exception):
        pass

    def run(command, **_):
        asked.append(command[0])
        if len(asked) == 1:
            raise FileNotFoundError
        if len(asked) == 5:
            raise Enough
        return type("Done", (), {"returncode": 1})

    monkeypatch.setattr(guard.subprocess, "run", run)
    with pytest.raises(Enough):
        guard.watch(time.time(), ["missing x", "poweroff"], again=0)
    assert asked == ["missing", "poweroff", "missing", "poweroff", "missing"]


def test_no_guard_when_it_is_gone_or_its_file_is_broken(tmp_path):
    assert guard.find(tmp_path) is None
    (tmp_path / guard.STATE).write_text("{")
    assert guard.find(tmp_path) is None
    (tmp_path / guard.STATE).write_text('{"pid": 99999999, "ends": 1}')
    assert guard.find(tmp_path) is None


def test_downloads_count_as_something_and_logs_do_not(tmp_path):
    long_ago = time.time() - 100
    idle = guard.Idle(tmp_path, 50, long_ago)
    (tmp_path / "model.log").write_text("error, error, error")
    assert idle.too_long()
    (tmp_path / guard.BEAT).touch()
    assert not idle.too_long()


def test_the_file_says_nothing_about_money_or_commands(tmp_path, started):
    found = guard.start(tmp_path, 5, ["true --secret abc"])
    started.append(found.pid)
    text = (tmp_path / guard.STATE).read_text()
    assert "secret" not in text
    assert set(__import__("json").loads(text)) == {"pid", "ends"}


def test_the_machine_ends_when_nothing_happens_any_more(tmp_path, started):
    out, ended = tmp_path / "out", tmp_path / "ended"
    found = guard.start(out, 60, [touch(ended)], idle=1.5 / 60)
    started.append(found.pid)
    for n in range(6):
        time.sleep(0.5)
        (out / "a.jsonl").write_text(str(n))
        (out / "server.log").write_text(str(n))
    assert not ended.exists()
    assert wait_for(ended)


def test_a_container_is_ended_through_its_first_program(monkeypatch):
    asked = []
    monkeypatch.setattr(guard.os, "kill", lambda *a: asked.append(a))
    assert "asked" in guard._end(guard.CONTAINER)
    assert asked == [(1, signal.SIGTERM)]
