"""A recogniser that the server starts itself on this computer."""

import json
import os
import signal
import subprocess
import sys
import time

import httpx
import pytest

from maximus_server import __main__ as main
from maximus_server.recognisers import RecogniserError, beside
from maximus_server.recognisers.beside import Beside
from maximus_server.settings import BadSettings, SpeechSettings

MADE_UP = """#!{python}
import http.server, json, os, sys, time
how = {how!r}
if how == "ends":
    sys.exit(3)
if how == "slow":
    time.sleep(60)
class Door(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({{"pid": os.getpid(), "env": dict(os.environ)}}).encode())
    def log_message(self, *_):
        pass
http.server.HTTPServer(("127.0.0.1", int(os.environ["PORT"])), Door).serve_forever()
"""


@pytest.fixture
def program(tmp_path):
    def write(how="good"):
        path = tmp_path / f"a recogniser {how}"
        path.write_text(MADE_UP.format(python=sys.executable, how=how))
        path.chmod(0o755)
        return path

    return write


@pytest.fixture
def start(program):
    made = []

    def begin(how="good", **options):
        made.append(Beside(program(how), **options))
        return made[-1]

    yield begin
    for one in made:
        one.close()


def about(running):
    return httpx.get(running.url.replace("/v1", "/health"), trust_env=False).json()


def is_there(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def is_back(running, pid):
    try:
        return about(running)["pid"] != pid
    except httpx.HTTPError:
        return False


def until(wanted, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if wanted():
            return True
        time.sleep(0.05)
    return False


def test_it_gets_a_port_and_a_key_and_none_of_our_secrets(start, monkeypatch):
    monkeypatch.setenv("MAXIMUS_MODEL_KEY", "made-up")
    running = start()
    env = about(running)["env"]
    assert env["PORT"] in running.url
    assert env["MAXIMUS_SPEECH_KEY"] == running.key
    assert "MAXIMUS_MODEL_KEY" not in env


def test_it_ends_when_it_is_closed(start):
    running = start()
    pid = about(running)["pid"]
    running.close()
    assert until(lambda: not is_there(pid))


def test_it_ends_with_the_server_even_if_that_is_killed(program):
    code = (
        "import sys, time, httpx; from pathlib import Path; from maximus_server.recognisers.beside import Beside\n"
        "b = Beside(Path(sys.argv[1])); print(httpx.get(b.url[:-3] + '/health', trust_env=False).text, flush=True)\n"
        "time.sleep(60)"
    )
    server = subprocess.Popen([sys.executable, "-c", code, program()], stdout=subprocess.PIPE)
    pid = json.loads(server.stdout.readline())["pid"]
    server.kill()
    server.wait()
    assert until(lambda: not is_there(pid))


@pytest.mark.parametrize("killed", ["the leash", "nobody"])
def test_nothing_of_it_is_left(program, start, tmp_path, killed):
    """A script may start the real program without ``exec``. And somebody may end the wrong process."""
    script = tmp_path / "script"
    script.write_text(f'#!/bin/sh\n"{program()}"\necho over\n')
    script.chmod(0o755)
    running = Beside(script)
    pid = about(running)["pid"]
    if killed == "the leash":
        running._over.set()  # it would be started again
        running._process.kill()
    running.close()
    assert until(lambda: not is_there(pid))


def test_it_is_started_again_at_the_same_address(start):
    running = start()
    pid = about(running)["pid"]
    os.kill(pid, signal.SIGKILL)

    assert until(lambda: is_back(running, pid))


def test_one_that_ends_again_and_again_is_not_started_without_a_pause(start, program, monkeypatch, caplog):
    monkeypatch.setattr(beside, "PAUSES_S", (0.2, 0.4))
    running = start()
    pid = about(running)["pid"]
    program("good").write_text(MADE_UP.format(python=sys.executable, how="ends"))
    os.kill(pid, signal.SIGKILL)
    time.sleep(2)
    assert 1 < caplog.text.count("started again") < 8
    program("good")  # it works once more
    assert until(lambda: is_back(running, pid))


def test_one_that_hangs_when_it_is_started_again_is_not_waited_for(start, program, monkeypatch):
    monkeypatch.setattr(beside, "PAUSES_S", (0.1,))
    monkeypatch.setattr(beside, "START_SECONDS", 0.5)
    running = start(start_seconds=20)
    pid = about(running)["pid"]
    program("good").write_text(MADE_UP.format(python=sys.executable, how="slow"))
    os.kill(pid, signal.SIGKILL)
    time.sleep(1)
    monkeypatch.setattr(beside, "START_SECONDS", 20)
    program("good")
    assert until(lambda: is_back(running, pid))


@pytest.mark.parametrize(("how", "why"), [("ends", "ended at once"), ("slow", "took too long")])
def test_one_that_does_not_start_says_so(start, how, why):
    with pytest.raises(RecogniserError, match=why):
        start(how, start_seconds=20 if how == "ends" else 0.5)


# ---- the settings


def test_a_program_takes_the_place_of_an_address(program):
    env = {"MAXIMUS_SPEECH_PROGRAM": str(program()), "MAXIMUS_SPEECH_PROVIDER": "nemo"}
    found = SpeechSettings.from_env(env)
    assert (found.program, found.provider, found.url) == (program(), "nemo", "")
    assert not found.is_open_to_others


@pytest.mark.parametrize("name", ["URL", "KEY"])
def test_a_program_gets_its_address_and_its_key_from_us(program, name):
    env = {"MAXIMUS_SPEECH_PROGRAM": str(program()), f"MAXIMUS_SPEECH_{name}": "http://127.0.0.1:1/v1"}
    with pytest.raises(BadSettings, match="MAXIMUS_SPEECH_PROGRAM"):
        SpeechSettings.from_env(env)


@pytest.mark.parametrize("path", ["recogniser", "/nowhere/recogniser", os.path.dirname(__file__), __file__])
def test_a_program_that_cannot_run_is_a_bad_setting(path):
    with pytest.raises(BadSettings, match="MAXIMUS_SPEECH_PROGRAM"):
        SpeechSettings.from_env({"MAXIMUS_SPEECH_PROGRAM": path})


def test_people_can_still_type_if_it_does_not_start(program, caplog):
    env = {"MAXIMUS_SPEECH_PROGRAM": str(program("ends")), "MAXIMUS_SPEECH_PROVIDER": "nemo"}
    assert main.speech_from(SpeechSettings.from_env(env)) is None
    assert "people can only type" in caplog.text
