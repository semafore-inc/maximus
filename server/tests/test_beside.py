"""A recogniser that the server starts itself on this computer."""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest
from made_up_beside import MadeUpBeside
from made_up_nemo import MadeUpNemo
from test_recognisers import sound
from test_voice import ready
from websockets.asyncio.server import serve

from maximus_server import __main__ as main
from maximus_server.recognisers import RecogniserError, beside
from maximus_server.recognisers.beside import Beside
from maximus_server.recognisers.nemo import NemoRecogniser
from maximus_server.recognisers.wire import Stuck
from maximus_server.settings import BadSettings, SpeechSettings
from maximus_server.speech import FinishedSpeech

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

    def begin(how="good", *, wait=True):
        made.append(Beside(program(how)))
        if wait:
            asyncio.run(made[-1].ready())
        return made[-1]

    yield begin
    for one in made:
        one.close()


def about(running):
    return httpx.get(running._door.url.replace("/v1", "/health"), trust_env=False).json()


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
    assert int(env["PORT"]) == running._door.port
    assert env["MAXIMUS_SPEECH_KEY"] == running._door.key
    assert "MAXIMUS_MODEL_KEY" not in env


def test_it_ends_when_it_is_closed(start):
    running = start()
    pid = about(running)["pid"]
    running.close()
    assert until(lambda: not is_there(pid))


def test_it_ends_with_the_server_even_if_that_is_killed(program):
    code = (
        "import asyncio, sys, time, httpx; from pathlib import Path; from maximus_server.recognisers.beside import Beside\n"
        "b = Beside(Path(sys.argv[1])); door = asyncio.run(b.ready()); print(httpx.get(door.url[:-3] + '/health', trust_env=False).text, flush=True)\n"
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
    asyncio.run(running.ready())
    pid = about(running)["pid"]
    if killed == "the leash":
        running._over.set()  # it would be started again
        running._process.kill()
    running.close()
    assert until(lambda: not is_there(pid))


def test_it_is_started_again_with_another_port_and_key(start):
    """Another program could have taken the port, or seen the key."""
    running = start()
    pid, before = about(running)["pid"], running._door
    os.kill(pid, signal.SIGKILL)

    assert until(lambda: is_back(running, pid))
    after = asyncio.run(running.ready())
    assert after.port != before.port
    assert after.key != before.key
    assert about(running)["env"]["MAXIMUS_SPEECH_KEY"] == after.key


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
    running = start()
    pid = about(running)["pid"]
    program("good").write_text(MADE_UP.format(python=sys.executable, how="slow"))
    monkeypatch.setattr(beside, "START_SECONDS", 0.5)
    os.kill(pid, signal.SIGKILL)
    time.sleep(1)
    monkeypatch.setattr(beside, "START_SECONDS", 20)
    program("good")
    assert until(lambda: is_back(running, pid))


@pytest.mark.parametrize(("how", "why"), [("ends", "ended at once"), ("slow", "took too long")])
def test_one_that_does_not_start_says_so_and_is_tried_again(start, program, monkeypatch, how, why):
    monkeypatch.setattr(beside, "PAUSES_S", (0.1,))
    if how == "slow":
        monkeypatch.setattr(beside, "START_SECONDS", 0.5)
    running = start(how, wait=False)
    assert running.trouble is None  # nobody knows yet
    with pytest.raises(RecogniserError, match=why):
        asyncio.run(running.ready())
    monkeypatch.setattr(beside, "START_SECONDS", 20)
    program(how).write_text(MADE_UP.format(python=sys.executable, how="good"))
    assert until(lambda: running.trouble is None)
    asyncio.run(running.ready())


def test_nobody_waits_for_it_to_start(start):
    began = time.monotonic()
    running = start("slow", wait=False)
    assert time.monotonic() - began < 1
    assert running.trouble is None


def test_the_first_sentence_waits_until_it_can_hear():
    came = []

    class Starting(MadeUpBeside):
        async def ready(self):
            await asyncio.sleep(0.3)
            came.append("ready")
            return await super().ready()

    async def main():
        async with MadeUpNemo(last="Yes.").running() as url:
            return [t async for t in NemoRecogniser("m", "", beside=Starting().at(url)).hear(sound())]

    assert asyncio.run(main()) == ["Yes."]
    assert came == ["ready"]


# ---- one whose port somebody else has


def test_people_are_told_while_somebody_else_answers_and_it_recovers_by_itself(start, monkeypatch):
    monkeypatch.setattr(beside, "PAUSES_S", (0.1,))
    monkeypatch.setattr(beside, "CHECK_SECONDS", 0.2)
    running = start()
    door = running._door
    with monkeypatch.context() as other:
        other.setattr(beside.peer, "holds", lambda *_: False)
        assert not running.holds(door, 1)  # a sentence finds out first
        assert until(lambda: running.trouble is not None)
        with pytest.raises(RecogniserError, match="another program"):
            asyncio.run(running.ready())
    assert until(lambda: running.trouble is None)  # and nobody has said anything
    assert asyncio.run(running.ready()).key != door.key


@pytest.mark.parametrize("how", ["refuses", "hangs up"])
def test_whoever_refuses_the_connection_may_have_seen_the_key(how):
    program = MadeUpBeside()

    async def gone(_reader, writer):
        writer.close()

    async def main():
        if how == "hangs up":
            made = await asyncio.start_server(gone, "127.0.0.1", 0)
        else:
            made = serve(None, "127.0.0.1", 0, process_request=lambda ws, _: ws.respond(403, ""))
        async with made as server:
            url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"
            async for _ in NemoRecogniser("m", "", beside=program.at(url)).hear(sound()):
                pass

    with pytest.raises(RecogniserError):
        asyncio.run(main())
    assert program.told == ["given up"]


# ---- one that hangs


@pytest.mark.parametrize("where", ["at the door", "after the sound"])
def test_a_sentence_without_an_answer_is_told(monkeypatch, where):
    monkeypatch.setattr("maximus_server.recognisers.wire.OPEN_SECONDS", 0.3)
    monkeypatch.setattr("maximus_server.recognisers.wire.STUCK_SECONDS", 0.3)
    program = MadeUpBeside()

    async def silent(ws):
        async for _ in ws:
            pass

    async def deaf(reader, writer):
        await reader.read()
        writer.close()

    async def main():
        make = asyncio.start_server(deaf, "127.0.0.1", 0) if where == "at the door" else None
        async with await make if make else serve(silent, "127.0.0.1", 0) as server:
            url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"
            async for _ in NemoRecogniser("m", "", beside=program.at(url)).hear(sound()):
                pass

    with pytest.raises(Stuck):
        asyncio.run(main())
    assert program.told == ["stuck"]


def test_a_sentence_with_an_answer_and_one_that_fails_are_not_stuck():
    program = MadeUpBeside()

    async def main(server):
        async with server.running() as url:
            return [t async for t in NemoRecogniser("m", "", beside=program.at(url)).hear(sound())]

    asyncio.run(main(MadeUpNemo(last="Yes.")))
    with pytest.raises(RecogniserError):
        asyncio.run(main(MadeUpNemo(fault="resource_exhausted")))
    assert program.told == ["heard"]


def test_one_that_hangs_is_started_anew(start):
    running = start()
    pid = about(running)["pid"]
    os.kill(pid, signal.SIGSTOP)  # it is there, and does nothing
    running.was_stuck()
    running.was_heard()
    running.was_stuck()
    time.sleep(0.3)
    assert is_there(pid)  # not twice in a row
    running.was_stuck()
    assert until(lambda: is_back(running, pid))
    asyncio.run(running.ready())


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


def test_people_can_type_at_once_and_are_told_when_nobody_can_hear_them(program, monkeypatch, caplog):
    made = []
    monkeypatch.setattr(beside, "PAUSES_S", (0.1,))
    monkeypatch.setattr(main, "Beside", lambda path: made.append(Beside(path)) or made[-1])
    monkeypatch.setattr(main, "transcriber_of", lambda recogniser: recogniser)
    monkeypatch.setattr(main, "LiveSpeech", lambda _, works: SimpleNamespace(works=works))
    env = {"MAXIMUS_SPEECH_PROGRAM": str(program("ends")), "MAXIMUS_SPEECH_PROVIDER": "nemo"}
    source = main.speech_from(SpeechSettings.from_env(env))
    try:
        assert until(lambda: not source.works())
        assert "ended at once" in caplog.text
        program("ends").write_text(MADE_UP.format(python=sys.executable, how="good"))
        assert until(source.works)
    finally:
        made[0].close()


def test_each_connection_is_told_whether_somebody_can_hear_it_now():
    async def transcribe(_utterance):
        return ""

    source = FinishedSpeech(transcribe)
    assert ready(source)["voice"] is True
    source.works = False
    assert ready(source)["voice"] is False
