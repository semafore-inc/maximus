# mypy: ignore-errors
import json
import os
import subprocess
import sys
import time
from dataclasses import replace

import httpx
import pytest

from bench import servers
from bench.servers import Candidate, ServerError
from bench.speech.hear import PROTOCOLS

COMMIT = "0" * 40
STAND_IN = (sys.executable, "-m", "bench.stand_in", "--port", "{port}", "--model", "{model}")


def one(*command, **more):
    known = {"name": "x", "kind": "vision", "model": "org/m", "revision": COMMIT, "precision": "none"}
    return Candidate(
        **{**known, "command": command or STAND_IN, "download": False, "ready_minutes": 0.6, **more}
    )


def test_the_real_candidates_are_pinned_and_few():
    found = servers.load()
    kinds = [c.kind for c in found.values()]
    assert 2 <= kinds.count("vision") <= 4
    assert 2 <= kinds.count("speech") <= 3
    for c in found.values():
        assert "{port}" in c.command
        assert "127.0.0.1" in c.command, "nobody else may reach a model server"
        if c.kind == "speech":
            assert c.protocol in PROTOCOLS
        if "--trust-remote-code" in c.command:
            assert "--code-revision" in c.command
        if c.kind == "vision":
            assert "--enable-prompt-tokens-details" in c.command, "reuse could not be seen"
            assert "--enable-prefix-caching" in c.command


@pytest.mark.parametrize("change", [{"revision": "main"}, {"kind": "other"}, {"file": "a.gguf"}])
def test_what_is_not_pinned_is_refused(change, tmp_path):
    entry = {
        "name": "x",
        "kind": "vision",
        "model": "m",
        "revision": COMMIT,
        "precision": "p",
        "command": ["a"],
        **change,
    }
    path = tmp_path / "c.toml"
    path.write_text("[[candidate]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in entry.items()))
    with pytest.raises(ValueError, match="x: "):
        servers.load(path)


def test_a_server_is_started_and_everything_it_started_is_stopped(tmp_path):
    child = tmp_path / "child"
    code = (
        "import subprocess, sys; p = subprocess.Popen(['sleep', '600']); "
        f"open({str(child)!r}, 'w').write(str(p.pid)); "
        "from bench.stand_in import main; main(sys.argv[1:])"
    )
    log = tmp_path / "log"
    with servers.running(
        one(sys.executable, "-c", code, "--port", "{port}", "--model", "{model}"), "", log
    ) as found:
        listed = httpx.get(f"{found.http}/models").json()
        assert listed["data"][0]["id"] == "org/m"
        pid = int(child.read_text())
        os.kill(pid, 0)
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"{found.http}/models")
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_a_server_that_ends_at_once_says_why(tmp_path):
    bad = one(sys.executable, "-c", "raise SystemExit('out of memory')")
    with pytest.raises(ServerError, match="out of memory"), servers.running(bad, "", tmp_path / "log"):
        pass


def test_a_server_that_never_answers_is_given_up(tmp_path):
    slow = one(sys.executable, "-c", "import time; print('loading', flush=True); time.sleep(600)")
    began = time.monotonic()
    with (
        pytest.raises(ServerError, match="not ready"),
        servers.running(slow, "", tmp_path / "log", limit_s=1),
    ):
        pass
    assert time.monotonic() - began < 10


def test_a_program_that_is_not_there(tmp_path):
    with (
        pytest.raises(ServerError, match="could not be started"),
        servers.running(one("no-such-program"), "", tmp_path / "log"),
    ):
        pass


def test_json_in_a_command_keeps_its_braces():
    names = {"port": "1", "weights": "w", "model": "m", "revision": "r"}
    assert servers._filled('{"mode":"X"} {port} {model}', names) == '{"mode":"X"} 1 m'


def hub(tmp_path, monkeypatch, body):
    program = tmp_path / "bin" / "hf"
    program.parent.mkdir()
    program.write_text(f"#!/bin/sh\n{body}\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(program.parent), prepend=os.pathsep)
    monkeypatch.setattr(servers.time, "sleep", lambda _: None)


def test_a_download_with_another_content_is_refused(tmp_path, monkeypatch):
    file = tmp_path / "a.gguf"
    file.write_bytes(b"weights")
    hub(tmp_path, monkeypatch, f"echo {file}")
    good = one(download=True, file="a.gguf", sha256=servers._sha256(file))
    assert servers.fetch(good, tmp_path) == str(file)
    with pytest.raises(ServerError, match="not the file"):
        servers.fetch(replace(good, sha256="0" * 64), tmp_path)


def test_a_download_is_tried_again_and_then_given_up(tmp_path, monkeypatch):
    hub(tmp_path, monkeypatch, f"echo x >> {tmp_path}/tries; exit 1")
    with pytest.raises(ServerError, match="could not be downloaded"):
        servers.fetch(one(download=True), tmp_path)
    assert (tmp_path / "tries").read_text().count("x") == 3


def test_only_the_delay_is_changed(tmp_path):
    weights = tmp_path / "w"
    weights.mkdir()
    (weights / "big.safetensors").write_bytes(b"1")
    (weights / "tekken.json").write_text(
        json.dumps({"audio": {"transcription_delay_ms": 480, "rate": 1}, "v": 2})
    )
    copy = servers.with_delay(weights, tmp_path / "copy", 240)
    assert json.loads((copy / "tekken.json").read_text()) == {
        "audio": {"transcription_delay_ms": 240, "rate": 1},
        "v": 2,
    }
    assert (copy / "big.safetensors").read_bytes() == b"1"
    assert json.loads((weights / "tekken.json").read_text())["audio"]["transcription_delay_ms"] == 480
    (weights / "tekken.json").write_text("{}")
    with pytest.raises(ServerError, match="no delay"):
        servers.with_delay(weights, tmp_path / "copy", 240)


def test_a_server_that_a_killed_run_left_behind_is_stopped(tmp_path):
    left = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(600)", "4711"], start_new_session=True
    )
    other = subprocess.Popen(["/bin/sleep", "600"], start_new_session=True)
    (tmp_path / "a.pid").write_text(f"{left.pid} 4711")
    (tmp_path / "b.pid").write_text(f"{other.pid} 4711")
    servers.stop_leftovers(tmp_path)
    assert left.wait(5) != 0
    assert other.poll() is None, "another program got that number"
    assert not list(tmp_path.glob("*.pid"))
    other.kill()
