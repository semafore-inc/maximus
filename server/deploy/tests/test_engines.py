import asyncio
import logging
import os
import signal
import subprocess
import sys
import time

import pytest
from hosted import device, engine, hosted

from maximus_hosting import engines as e
from maximus_hosting.config import Hosting
from maximus_hosting.engines import Command, Engine, EngineGone
from maximus_hosting.server import speech_from
from maximus_server.settings import BadSettings


def test_only_numbers_and_kinds_of_errors_are_said():
    numbers = (
        "Avg prompt throughput: 12.5 tokens/s, Avg generation throughput: 3.0 tokens/s, "
        "Running: 2 reqs, Waiting: 0 reqs"
    )
    assert e.what_may_be_said(f"INFO [loggers.py] Engine 000: {numbers}, GPU KV cache usage: 1%") == numbers
    assert e.what_may_be_said("ValueError: cannot read 'my password is x'") == "ValueError"
    assert e.what_may_be_said("torch.cuda.OutOfMemoryError: tried") == "torch.cuda.OutOfMemoryError"
    assert e.what_may_be_said("the person said Error in the report") is None
    assert e.what_may_be_said("Received request: open my mail") is None


def test_an_engine_learns_no_secret_of_ours():
    env = e.environment(
        {"PATH": "/bin", "MAXIMUS_TOKEN": "x", "SEMAFORE_KEY": "y", "SEMAPHORE_A": "z", "PYTHONPATH": "z"}, "key"
    )
    assert {"PATH", "VLLM_API_KEY", "HF_HUB_OFFLINE"} <= env.keys()
    assert not {"x", "y", "z"} & set(env.values())


def test_what_an_engine_prints_about_people_is_kept_back(run, caplog):
    caplog.set_level(logging.DEBUG)

    async def scene():
        async with hosted(engines=(engine("--leaks"),), model="made-up") as server, device(server) as d:
            await d.ready()
            d.show()
            d.type("a very private sentence")
            await d.task("done")

    run(scene())
    ours = [r.getMessage() for r in caplog.records if r.name == "maximus.hosting"]
    assert "vision: engine: loading" in ours
    assert "vision: ValueError" in ours
    assert "private" not in caplog.text


def test_an_engine_that_cannot_start(run):
    for words in (("/does/not/exist",), (sys.executable, "-c", "raise SystemExit(3)")):
        with pytest.raises(EngineGone):
            run(Engine(Command("vision", words, "/health"), {}).start(5))


def test_an_engine_that_hangs_is_noticed(run, monkeypatch):
    monkeypatch.setattr(e, "_WATCH", 0.05)

    async def scene():
        one = Engine(engine(), {})
        await one.start(5)
        try:
            os.killpg(one._process.pid, signal.SIGSTOP)
            monkeypatch.setattr(Engine, "_well", lambda *_: asyncio.sleep(0, False))
            with pytest.raises(EngineGone, match="does not answer"):
                await one.watch()
        finally:
            await one.stop(0.1)

    run(scene())


def test_what_an_engine_started_ends_with_it(run, tmp_path):
    child = tmp_path / "child"
    code = (
        "import subprocess, sys, http.server;"
        f"p = subprocess.Popen(['sleep', '60']); open({str(child)!r}, 'w').write(str(p.pid));"
        "http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()"
    )

    async def scene():
        one = Engine(Command("vision", (sys.executable, "-c", code, "{port}"), "/"), {"PATH": "/bin:/usr/bin"})
        await one.start(5)
        await one.stop(0.5)
        await one.stop(0.1)  # a second time does no harm

    run(scene())
    time.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(int(child.read_text()), 0)


def make_speech(url, key):
    return (url, key)


def test_the_source_of_words_is_a_setting():
    assert speech_from(None, {}) is None
    assert speech_from("test_engines:make_speech", {}) == (None, None)
    one = Engine(Command("speech", ("x",), "/"), {})
    assert speech_from("test_engines:make_speech", {"speech": one}) == (one.url, one.key)
    for wrong in ("test_engines", "test_engines:nothing", "no_such_module:x"):
        with pytest.raises(BadSettings):
            speech_from(wrong, {})


def start(tmp_path, **env):
    """The real program, as in the container."""
    path = os.pathsep.join(p for p in sys.path if p)
    return subprocess.Popen(
        [sys.executable, "-m", "maximus_hosting"],
        env={"PYTHONPATH": path, "PORT": "0", "MAXIMUS_LISTEN": "127.0.0.1", **env},
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
def test_the_program_starts_and_ends(tmp_path, number):
    program = start(tmp_path, MAXIMUS_ENTRY="semafore", MAXIMUS_HOSTED_MODEL="demo")
    lines = []
    for line in program.stdout:
        lines.append(line)
        if "ready for" in line:
            break
    program.send_signal(number)
    rest, _ = program.communicate(timeout=5)
    assert program.returncode == 0, "".join(lines) + rest
    assert "SEMAPHORE_PHASE engines start\n" in lines
    assert "stopped" in rest


def test_the_program_says_what_is_wrong(tmp_path):
    program = start(tmp_path, MAXIMUS_ENTRY="nobody")
    said, _ = program.communicate(timeout=10)
    assert program.returncode == 2
    assert "MAXIMUS_ENTRY" in said

    (tmp_path / "m.json").write_text('{"serve": []}')
    program = start(tmp_path, MAXIMUS_ENTRY="semafore", MAXIMUS_HOSTED_MODEL="m", MAXIMUS_MODELS=str(tmp_path))
    said, _ = program.communicate(timeout=10)
    assert program.returncode == 1
    assert "vision could not be started" in said


def test_hosting_needs_no_engine_for_the_demo():
    assert Hosting("semafore", "demo").engines == ()
