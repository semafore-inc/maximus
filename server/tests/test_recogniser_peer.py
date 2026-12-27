"""Nobody else is believed in the place of the recogniser that the server started."""

import asyncio
import contextlib
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from made_up_beside import MadeUpBeside
from made_up_nemo import MadeUpNemo
from websockets.asyncio.server import serve

from maximus_server import __main__ as main
from maximus_server.recognisers import RecogniserError, peer, recogniser_from
from maximus_server.recognisers.beside import Beside
from maximus_server.recognisers.nemo import NemoRecogniser
from maximus_server.settings import SpeechSettings

PIECE = b"\x01\x00" * 1600  # 100 ms
LISTENS = """
import socket
one = socket.create_server(("127.0.0.1", 0)); print(one.getsockname()[1], flush=True)
kept = [one.accept() for _ in range(2)]; print("in", flush=True); input()
"""
#: Shares its port, as the real one does.
SHARES = """#!{python}
import asyncio, http, os, sys
sys.path.insert(0, {tests!r})
from made_up_nemo import MadeUpNemo
from websockets.asyncio.server import serve
nemo = MadeUpNemo(last="Mine.", key=os.environ["MAXIMUS_SPEECH_KEY"])
def door(ws, request):
    return ws.respond(http.HTTPStatus.OK, "") if request.path == "/health" else nemo._let_in(ws, request)
async def main():
    async with serve(nemo._talk, "127.0.0.1", int(os.environ["PORT"]), process_request=door, reuse_port=True):
        await asyncio.Event().wait()
asyncio.run(main())
"""


async def sound(pieces=3, gap=0.0):
    for _ in range(pieces):
        yield PIECE
        await asyncio.sleep(gap)


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="nobody can tell there")
def test_the_system_says_who_has_the_other_end():
    program = subprocess.Popen(
        [sys.executable, "-c", LISTENS],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    port = int(program.stdout.readline())
    with (
        socket.create_connection(("127.0.0.1", port)) as one,
        socket.create_connection(("127.0.0.1", port)) as two,
    ):
        assert program.stdout.readline() == "in\n"
        for ours in (one.getsockname()[1], two.getsockname()[1]):
            assert peer.holds(program.pid, port, ours)
            assert not peer.holds(os.getpgid(0), port, ours)  # we have only our own end of it
            assert not peer.holds(program.pid, ours, port)
        assert not peer.holds(program.pid, port, port)
    program.communicate("\n")
    assert not peer.holds(program.pid, port, ours)


def test_how_it_is_read_on_linux(tmp_path):
    (tmp_path / "net").mkdir()
    here = f"{int.from_bytes(peer.HERE, sys.byteorder):08X}"
    row = "   0: {}:1F90 {}:C350 {} 00000000:00000000 00:00000000 00000000  1000        0 {} 1 0000 20 4 30 10 -1\n"
    rows = [
        row.format(here, here, "01", 77),
        row.format(here, "0101A8C0", "01", 78),
        row.format(here, here, "06", 79),
    ]
    (tmp_path / "net/tcp").write_text("  sl  local_address rem_address   st ...\n" + "".join(rows))
    for pid, group, inode in ((10, 9, 77), (11, 8, 78), (12, 7, 79)):
        (tmp_path / f"{pid}/fd").mkdir(parents=True)
        (tmp_path / f"{pid}/stat").write_text(f"{pid} (a) name) S 1 {group} {group} 0 -1")
        (tmp_path / f"{pid}/fd/3").symlink_to(f"socket:[{inode}]")
    (tmp_path / "13").mkdir()  # it has just ended
    assert peer._on_linux(9, 8080, 50000, tmp_path)
    assert not peer._on_linux(9, 8080, 50001, tmp_path)
    assert not any(peer._on_linux(group, 8080, 50000, tmp_path) for group in (8, 7, 6))


def test_where_nobody_can_tell_nobody_is_believed(monkeypatch):
    monkeypatch.setattr(sys, "platform", "freebsd15")
    assert not peer.holds(os.getpgid(0), 1, 2)


def test_somebody_else_gets_no_sound_and_no_say():
    server, asked = MadeUpNemo([(1, "delta", "yes")], last="yes"), []

    class Asked(MadeUpBeside):
        def __init__(self, is_ours):
            super().__init__()
            self.holds = lambda door, ours: is_ours(ours)

    async def hear(is_ours):
        async with server.running() as url:
            return [
                text async for text in NemoRecogniser("m", "", beside=Asked(is_ours).at(url)).hear(sound())
            ]

    with pytest.raises(RecogniserError, match="another program"):
        asyncio.run(hear(lambda ours: asked.append(ours)))
    assert server.sound == b""
    [ours] = asked
    assert ours > 0
    assert asyncio.run(hear(lambda ours: True))[-1] == "yes"


def test_a_sentence_that_is_stopped_during_that_question_leaves_no_connection():
    asked = threading.Event()

    class Slow(MadeUpBeside):
        def holds(self, door, ours):
            asked.set()
            time.sleep(0.3)
            return True

    async def run():
        left = asyncio.Event()

        async def talk(ws):
            await ws.wait_closed()
            left.set()

        async with serve(talk, "127.0.0.1", 0) as server:
            url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"
            texts = NemoRecogniser("m", "", beside=Slow().at(url)).hear(sound())
            said = asyncio.ensure_future(anext(texts))
            await asyncio.to_thread(asked.wait, 5)
            said.cancel()
            async with asyncio.timeout(2):
                await left.wait()

    asyncio.run(run())


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="nobody can tell there")
def test_a_program_that_joins_the_port_is_not_believed(tmp_path, monkeypatch):
    path = tmp_path / "recogniser"
    path.write_text(SHARES.format(python=sys.executable, tests=str(Path(__file__).parent)))
    path.chmod(0o755)
    made = []
    monkeypatch.setattr(main, "Beside", lambda program: made.append(Beside(program)) or made[-1])
    monkeypatch.setattr(main, "LiveSpeech", lambda recogniser, works: recogniser)
    monkeypatch.setattr(main, "transcriber_of", lambda recogniser: recogniser)
    env = {"MAXIMUS_SPEECH_PROGRAM": str(path), "MAXIMUS_SPEECH_PROVIDER": "nemo"}
    recogniser = main.speech_from(SpeechSettings.from_env(env))
    thief, came = MadeUpNemo(last="Stolen."), []

    async def said():
        try:
            return [text async for text in recogniser.hear(sound())][-1]
        except RecogniserError as error:
            return str(error)

    async def talk(ws):
        came.append(ws.request.headers["Authorization"])
        with contextlib.suppress(Exception):
            await thief._talk(ws)

    async def run():
        assert await said() == "Mine."
        async with serve(talk, "127.0.0.1", made[0]._door.port, reuse_port=True):
            answers = set()
            for _ in range(60):  # Linux shares the connections out, and macOS gives them to the newest
                answers.add(await said())
                if came:
                    break
        assert came
        assert thief.sound == b""
        assert "another program answered in the place of the recogniser" in answers
        assert answers <= {"Mine.", "another program answered in the place of the recogniser"}
        # It has seen the key. So that is worth nothing any more, and the recogniser is somewhere else.
        assert await said() == "Mine."
        assert f"Bearer {made[0]._door.key}" not in came

    try:
        asyncio.run(run())
    finally:
        made[0].close()


def test_only_a_program_of_ours_is_checked():
    found = SpeechSettings.from_env({"MAXIMUS_SPEECH_URL": "http://h/v1", "MAXIMUS_SPEECH_PROVIDER": "nemo"})
    assert found.beside is None
    assert recogniser_from(found)._beside is None


# ---- how long it takes


@pytest.mark.parametrize("places", [True, False])
def test_the_time_to_the_finished_text_is_told_without_the_text(caplog, places):
    caplog.set_level(logging.INFO, "maximus.speed")
    server = MadeUpNemo([(3200, "delta", "secret")], last="Secret.", places=places)

    async def hear():
        async with server.running() as url:
            return [text async for text in NemoRecogniser("m", url).hear(sound(5, gap=0.1))]

    asyncio.run(hear())
    [line] = [record.getMessage() for record in caplog.records if record.name == "maximus.speed"]
    found = re.fullmatch(
        r"the finished text of 0\.5 s of sound: (\d+) ms after its end, (\d+ ms|unknown) after the last word",
        line,
    )
    assert found, line
    assert (found[2] != "unknown") == places
    if places:  # the word was written down after 0.1 s of 0.5 s
        assert 380 <= int(found[2].split()[0]) - int(found[1]) <= 420


def test_silence_has_no_time(caplog):
    caplog.set_level(logging.INFO, "maximus.speed")

    async def hear():
        async with MadeUpNemo().running() as url:
            return [text async for text in NemoRecogniser("m", url).hear(sound())]

    asyncio.run(hear())
    assert json.dumps([record.name for record in caplog.records]).count("maximus.speed") == 0
