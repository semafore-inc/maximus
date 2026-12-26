"""The one command for a first try, with a made-up service. The key comes in as it would be pasted."""

import asyncio
import contextlib
import os
import pty
import signal
import socket
import sys
import time
from pathlib import Path

import httpx
import pytest

from maximus_server.testing.service import KEY, MadeUpService

SCRIPT = Path(__file__).parents[1] / "try-hosted.sh"


def free_port():
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


def usual_signals():
    """Whoever runs these tests with ``&`` has them ignore Control+C, and every program that they start."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def as_in_the_background():
    signal.signal(signal.SIGINT, signal.SIG_IGN)


async def started(tmp_path, url, key, *words, signals=usual_signals, **more):
    port = free_port()
    env = {
        "PATH": os.environ["PATH"], "HOME": str(tmp_path), "PYTHON": sys.executable, "PORT": "1", "MAXIMUS_TRY_PORT": str(port),
        "MAXIMUS_TRY_URL": url, "MAXIMUS_TRY_MODEL": "org/small",
        "MAXIMUS_MODEL_URL": "https://my-own-gpu.example", "MAXIMUS_MODEL": "mine",
        "MAXIMUS_MODEL_KEY": "of-my-own-gpu", "XDG_STATE_HOME": str(tmp_path / "elsewhere"), **more,
    }  # fmt: skip
    pipe = asyncio.subprocess.PIPE
    process = await asyncio.create_subprocess_exec(
        str(SCRIPT),
        *words,
        env=env,
        stdin=pipe,
        stdout=pipe,
        stderr=asyncio.subprocess.STDOUT,
        preexec_fn=signals,
    )
    process.stdin.write(key.encode() + b"\n")
    process.stdin.close()
    return process, port


async def healthy(port):
    async with httpx.AsyncClient(trust_env=False) as http:
        for _ in range(200):
            try:
                return (await http.get(f"http://127.0.0.1:{port}/health")).status_code == 200
            except httpx.HTTPError:
                await asyncio.sleep(0.1)
    return False


@pytest.mark.parametrize("words", [(), ("deepseek-v4.1-flash-1214",)])
def test_the_server_starts_with_a_key_that_nobody_sees(tmp_path, words):
    service = MadeUpService(model="org/small", provider="somebody/fp4")
    names = {"MAXIMUS_MODEL_PROVIDER": "somebody/fp4"}

    async def scene():
        async with service.running() as url:
            process, port = await started(tmp_path, url, KEY, *words, **names)
            up = await healthy(port)
            process.terminate()
            said, _ = await process.communicate()
            return up, said.decode()

    up, said = asyncio.run(scene())
    assert up, said
    assert "hosted service: openrouter" in said
    assert KEY not in said
    assert service.asked == []
    assert "4.8 in all" in said
    assert KEY not in "".join(file.read_text() for file in tmp_path.rglob("*") if file.is_file())


@pytest.mark.parametrize(
    ("key", "words", "why"),
    [
        ("wrong", (), "does not accept the key"),
        ("", (), "needs its key"),
        (KEY, ("unknown",), "There is no"),
    ],
)
def test_it_says_why_it_does_not_start(tmp_path, key, words, why):
    names = {"MAXIMUS_MODEL_PROVIDER": "somebody/fp4"}

    async def scene():
        async with MadeUpService().running() as url:
            process, _ = await started(tmp_path, url, key, *words, **names)
            said, _ = await process.communicate()
            return process.returncode, said.decode()

    code, said = asyncio.run(scene())
    assert code == 2, said
    assert why in said


def test_a_second_command_stops_it_and_what_was_spent_stays(tmp_path):
    service = MadeUpService(model="org/small", provider="somebody/fp4")
    names = {"MAXIMUS_MODEL_PROVIDER": "somebody/fp4"}
    spent = tmp_path / ".local" / "state" / "maximus" / "spent.json"

    async def command(url, *words):
        process, _ = await started(tmp_path, url, KEY, *words, **names)
        said, _ = await asyncio.wait_for(process.communicate(), 20)
        return process.returncode, said.decode()

    async def scene():
        async with service.running() as url:
            nothing = await command(url, "stop")
            process, port = await started(tmp_path, url, KEY, **names)
            assert await healthy(port)
            listed = await asyncio.create_subprocess_exec(
                "ps", "eww", "-p", str(process.pid), stdout=asyncio.subprocess.PIPE
            )
            seen = (await listed.communicate())[0].decode()
            twice = await command(url)
            stopped = await command(url, "stop")
            said, _ = await process.communicate()
            spent.write_text('{"day": "2020-01-01", "usd": 1, "all": 4.5}')
            again, port = await started(tmp_path, url, KEY, **names)
            assert await healthy(port)
            await command(url, "stop")
            return nothing, seen, twice, stopped, said.decode(), (await again.communicate())[0].decode()

    nothing, seen, twice, stopped, said, again = asyncio.run(scene())
    assert nothing == (0, "It is not running\n")
    assert "maximus_server" in seen
    assert KEY not in seen
    assert twice[0] == 1
    assert "already running" in twice[1]
    assert stopped == (0, "Stopped\n")
    assert "Traceback" not in said
    assert "4.5000 are spent" in again


def test_a_server_that_a_script_has_started_with_an_ampersand_stops_too(tmp_path):
    service = MadeUpService(model="org/small", provider="somebody/fp4")
    names = {"MAXIMUS_MODEL_PROVIDER": "somebody/fp4"}

    async def scene():
        async with service.running() as url:
            server, port = await started(tmp_path, url, KEY, signals=as_in_the_background, **names)
            try:
                assert await healthy(port)
                stop, _ = await started(tmp_path, url, KEY, "stop", **names)
                said, _ = await asyncio.wait_for(stop.communicate(), 20)
                await asyncio.wait_for(server.communicate(), 5)
                return said.decode()
            finally:
                if server.returncode is None:
                    server.kill()

    assert asyncio.run(scene()) == "Stopped\n"
    assert not (tmp_path / ".local/state/maximus/try.pid").exists()


def test_stop_leaves_every_other_program_alone(tmp_path):
    """Its number may belong to somebody else by now, even to another server of ours."""
    state = tmp_path / ".local/state/maximus"
    state.mkdir(parents=True)
    words = [sys.executable, "-c", "import time; time.sleep(60)  # maximus_server"]

    async def scene():
        other = await asyncio.create_subprocess_exec(*words)
        try:
            (state / "try.pid").write_text(f"{other.pid}\nThu Jan  1 00:00:00 2026\n")
            stop, _ = await started(tmp_path, "http://127.0.0.1:9/api/v1", KEY, "stop")
            said, _ = await asyncio.wait_for(stop.communicate(), 20)
            return said.decode(), other.returncode
        finally:
            other.kill()
            await other.wait()

    assert asyncio.run(scene()) == ("It is not running\n", None)


@pytest.mark.parametrize(
    "keys", [b"\x03", b"\x04", KEY.encode() + b"\n"], ids=["control-c", "control-d", "a wrong key"]
)
def test_a_key_at_the_keyboard_is_never_shown(tmp_path, keys):
    """With a real terminal, because only there is something shown."""
    env = {**os.environ, "HOME": str(tmp_path), "PYTHON": sys.executable, "PORT": "1"}
    env = {k: v for k, v in env.items() if not k.startswith("MAXIMUS_")}
    env |= {
        "MAXIMUS_TRY_PORT": str(free_port()),
        "MAXIMUS_TRY_URL": f"http://127.0.0.1:{free_port()}/api/v1",
        "MAXIMUS_TRY_MODEL": "org/small",
    }
    child, terminal = pty.fork()
    if child == 0:
        usual_signals()
        os.execve(str(SCRIPT), [str(SCRIPT)], env)  # noqa: S606
    said = b""

    def read_until(words):
        nonlocal said
        with contextlib.suppress(OSError):  # Linux says so at the end of a terminal, and macOS gives nothing
            while words not in said and (more := os.read(terminal, 1000)):
                said += more

    read_until(b"paste it")
    time.sleep(0.5)
    os.write(terminal, keys)
    read_until(b"hosted service")
    with contextlib.suppress(ProcessLookupError):
        os.kill(child, signal.SIGINT)
    read_until(b"until its end")
    _, status = os.waitpid(child, 0)
    assert KEY.encode() not in said
    assert b"Traceback" not in said
    if keys != KEY.encode() + b"\n":
        assert os.waitstatus_to_exitcode(status) in (130, 2)
        assert b"hosted service" not in said
