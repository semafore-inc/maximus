# mypy: ignore-errors
import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from bench import guard, servers

MACHINE = Path(guard.__file__).parent / "machine"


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
    end = time.monotonic() + 15
    while guard.find(tmp_path) != first and time.monotonic() < end:  # under load, it takes a moment to begin
        time.sleep(0.05)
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


def test_a_file_from_another_machine_is_no_guard(tmp_path, started):
    other = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True)
    started.append(other.pid)
    (tmp_path / guard.STATE).write_text(json.dumps({"pid": other.pid, "ends": time.time() + 3600}))
    assert guard.find(tmp_path) is None
    started.append(guard.start(tmp_path, 5, ["true"]).pid)
    assert guard.find(tmp_path) is not None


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


def test_it_starts_with_nothing_but_python_and_a_second_start_changes_nothing(tmp_path):
    """On a new machine nothing is installed yet, and the limit has to run before that."""
    command = [
        sys.executable, "-I", "-S", str(Path(guard.__file__)), "start", str(tmp_path / "out"), "5", "--then", "true",
    ]  # fmt: skip
    first = subprocess.run(command, capture_output=True, text=True, timeout=30)  # noqa: S603
    assert first.returncode == 0, first.stderr
    found = guard.find(tmp_path / "out")
    try:
        assert 280 < found.left_s <= 300
        again = subprocess.run(  # noqa: S603
            [*command[:6], "60", *command[7:]], capture_output=True, text=True, timeout=30
        )
        assert again.returncode == 0
        assert guard.find(tmp_path / "out") == found, "nothing moves the end"
    finally:
        os.kill(found.pid, signal.SIGKILL)


def test_the_first_program_of_the_machine_is_the_timer():
    """If the timer came after the installation, an installation that hangs would have no limit."""
    asked = json.loads((MACHINE / "runpod.json").read_text(encoding="utf-8"))
    assert asked["entrypoint"][0] == "timeout"
    assert asked["cmd"][0].endswith("exec sleep infinity")
    assert asked["restarts"] == {"policy": "NEVER", "terminateOnExit": True}
    assert not asked["startSsh"], "that would need a key in the account"
    assert "$PUBLIC_KEY" in asked["cmd"][0]
    assert "FILL IN" in asked["env"]["PUBLIC_KEY"]
    assert "FILL IN" in asked["stopAt"], "Runpod refuses it until somebody has set it"


def test_the_image_of_the_machine_is_the_pinned_one():
    asked = json.loads((MACHINE / "runpod.json").read_text(encoding="utf-8"))
    engine = tomllib.loads((MACHINE.parent / "candidates.toml").read_text(encoding="utf-8"))["engine"]
    assert asked["image"].endswith("@" + engine["digest"])


def test_the_run_names_every_candidate_once():
    script = (MACHINE / "run.sh").read_text(encoding="utf-8")
    halves = re.findall(r"^(?:first|second)=\((.*)\)$", script, re.MULTILINE)
    assert " ".join(halves).split() == list(servers.load())


@pytest.mark.parametrize("trial", [False, True])
def test_the_run_goes_on_after_a_failure(tmp_path, trial):
    """With programs that only write down how they were called. The first model fails."""
    for name, does in {
        "bench/candidates.toml": "",
        "bench/guard.py": "",
        "bench/machine/prepare.sh": "#!/bin/sh\n",
        ".venv/bin/python": '#!/bin/sh\necho "$*" >> called\n[ "$3 $4" != "model holo-3.1-4b" ]\n',
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(does)
        (tmp_path / name).chmod(0o755)
    chosen = {"MODELS": "holo-3.1-4b voxtral-mini-realtime"} if trial else {}
    done = subprocess.run(  # noqa: S603
        ["/bin/bash", str(MACHINE / "run.sh"), "out", "v", "50", *(["--quick"] if trial else [])],
        cwd=tmp_path, env={"PATH": os.environ["PATH"], **chosen}, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    called = [line.split()[2:] for line in (tmp_path / "called").read_text().splitlines()]
    assert called[0] == ["voices", "--voices", "v"], "wrong voices are noticed before anything is downloaded"
    names = chosen["MODELS"].split() if trial else list(servers.load())
    assert [c[1] for c in called if c[0] == "model"] == names
    assert sum(c[0] == "decide" for c in called) == len(names)
    assert all(("--quick" in c) == trial for c in called if c[0] == "model")
    assert "NOT ALL OF IT: holo-3.1-4b" in done.stdout
    assert "MEASURED voxtral-mini-realtime" in done.stdout
    assert "DONE" in done.stdout
