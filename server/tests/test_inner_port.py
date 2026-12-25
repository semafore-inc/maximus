"""The runtime behind the door listens on this computer. Whoever goes around the door gets nothing."""

import asyncio
import contextlib
import json
import math
import struct

import pytest
import semafore as sf
from semafore.client import connect_agent

from maximus_server import door, guests, newer
from maximus_server import messages as m
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.settings import Door
from maximus_server.speech import FinishedSpeech, LiveSpeech

needs_live = pytest.mark.skipif(not newer.HAS_LIVE_SPEECH, reason="semafore has no live speech")
TOKEN = "correct-horse-battery-staple"
FEATURES = ("text.control", "app.events")
HELLO = {"v": 1, "epoch": 1}


@contextlib.asynccontextmanager
async def serving(monkeypatch, entry, *, agent=None):
    """A server, with its own port and the port of the runtime behind it."""
    inner, bind = [], door.Doorkeeper.__init__

    def note(self, token, port, *rest, **options):
        inner.append(port)
        bind(self, token, port, *rest, **options)

    monkeypatch.setattr(door.Doorkeeper, "__init__", note)
    port = asyncio.get_running_loop().create_future()
    agent = agent or build_agent(demo_model())
    task = asyncio.create_task(door.serve(agent, "127.0.0.1", 0, entry, ready=port.set_result))
    try:
        async with asyncio.timeout(15):
            yield await port, inner[0]
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def greeted(port, *, token=TOKEN, session=None, seconds=1.0, headers=None):
    """Whether somebody who says hello at this port gets an answer from Maximus."""
    given = {"Authorization": f"Bearer {token}", **(headers or {})}
    connection = await connect_agent(f"ws://127.0.0.1:{port}/agent", headers=given, required=FEATURES)
    if session is not None:
        connection.session_id = session
    connection.send_json(HELLO, track=m.HELLO_TRACK)

    async def ready():
        async for event in connection:
            if m.READY in str(event):
                return True
        return False

    try:
        async with asyncio.timeout(seconds):
            return await ready()
    except TimeoutError:
        return False
    finally:
        connection.close()


def test_the_door_leads_in_and_the_way_around_it_does_not(monkeypatch, caplog):
    async def main():
        async with serving(monkeypatch, Door(TOKEN)) as (port, inner):
            assert await greeted(port)
            assert not await greeted(inner)
            assert await greeted(port)

    asyncio.run(main())
    assert "did not come through the door" in caplog.text
    assert TOKEN not in caplog.text


def test_the_name_of_somebody_elses_session_does_not_help(monkeypatch):
    async def main():
        async with serving(monkeypatch, Door(TOKEN)) as (port, inner):
            guest = await connect_agent(
                f"ws://127.0.0.1:{port}/agent",
                headers={"Authorization": f"Bearer {TOKEN}"},
                required=FEATURES,
            )
            assert not await greeted(inner, session=guest.session_id)
            guest.close()

    asyncio.run(main())


NAMES = [
    {door.NAME_HEADER: "{name}"},
    {door.NAME_HEADER: "{name}", "x-semaphore-resident-attachment": "1"},
    {door.NAME_HEADER: "{name}", "x-semaphore-resident-attachment": "2"},
    {"x-semafore-session": "{name}"},
]


@pytest.mark.parametrize("headers", NAMES)
def test_who_knows_the_name_of_a_session_gets_nothing_and_changes_nothing(monkeypatch, headers):
    """Even if a name got out: the runtime would open a second session under it."""

    async def main():
        async with serving(monkeypatch, Door(TOKEN)) as (port, inner):
            guest = await connect_agent(
                f"ws://127.0.0.1:{port}/agent",
                headers={"Authorization": f"Bearer {TOKEN}"},
                required=FEATURES,
            )
            guest.send_json(HELLO, track=m.HELLO_TRACK)
            heard = []

            async def listen():
                async for event in guest:
                    heard.append(str(event))

            listening = asyncio.create_task(listen())
            await asyncio.sleep(0.5)
            before = len(heard)
            named = {key: value.format(name=guest.session_id) for key, value in headers.items()}
            assert not await greeted(inner, headers=named)
            other = await connect_agent(f"ws://127.0.0.1:{inner}/agent", headers=named, required=FEATURES)
            other.send_json({"v": 1, "epoch": 1, "ask": 50, "text": "open the settings"}, track=m.TYPED_TRACK)
            other.send_json({"v": 1, "epoch": 9, "event": "stop"}, track=m.CONTROL_TRACK)
            await asyncio.sleep(0.5)
            assert not [event for event in heard[before:] if "maximus." in event]
            other.close()
            await asyncio.sleep(0.3)
            guest.send_json({"v": 1, "epoch": 1, "ask": 1, "text": "open the settings"}, track=m.TYPED_TRACK)
            await asyncio.sleep(1)
            assert [event for event in heard[before:] if m.TASK in event]
            listening.cancel()
            guest.close()

    asyncio.run(main())


@pytest.mark.parametrize("live", [False, pytest.param(True, marks=needs_live)])
def test_sound_from_around_the_door_never_reaches_the_recogniser(monkeypatch, live):
    heard = []

    def source():
        if not live:
            return FinishedSpeech(transcribe)
        script = [{"at_ms": 100, "settled": "open the settings"}]
        recogniser = sf.models.fake_streaming_transcriber([script])
        stream = recogniser.stream
        monkeypatch.setattr(
            recogniser, "stream", lambda speech: heard.append(speech) or stream(speech), raising=False
        )
        return LiveSpeech(recogniser)

    async def transcribe(utterance):
        heard.append(utterance)
        return "open the settings"

    async def speak(port):
        given = {"Authorization": f"Bearer {TOKEN}"}
        connection = await connect_agent(
            f"ws://127.0.0.1:{port}/agent", headers=given, required=(*FEATURES, "audio.input")
        )
        track = connection.open_audio("mic")
        tone = struct.pack("<320h", *(int(12000 * math.sin(i * 0.3)) for i in range(320)))
        for sound in [tone] * 40 + [bytes(640)] * 80:
            track.send_pcm(sound)
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.5)
        connection.close()
        return len(heard)

    async def main():
        agent = build_agent(demo_model(), speech=source())
        async with serving(monkeypatch, Door(TOKEN), agent=agent) as (port, inner):
            return await speak(inner), await speak(port)

    assert asyncio.run(main()) == (0, 1)


def test_names_are_long_random_and_in_no_log(monkeypatch, caplog):
    caplog.set_level("DEBUG")

    async def main():
        names = []
        async with serving(monkeypatch, Door(TOKEN)) as (port, _):
            for _ in range(3):
                guest = await connect_agent(
                    f"ws://127.0.0.1:{port}/agent",
                    headers={"Authorization": f"Bearer {TOKEN}"},
                    required=FEATURES,
                )
                guest.send_json(HELLO, track=m.HELLO_TRACK)
                await asyncio.sleep(0.2)
                names.append(guest.session_id)
                guest.close()
            await asyncio.sleep(0.3)
        return names

    names = asyncio.run(main())
    assert len({name[:12] for name in names}) == 3
    assert all(len(name) >= 48 and name not in caplog.text for name in names)


def test_a_runtime_that_names_sessions_itself_serves_nobody(monkeypatch, caplog):
    monkeypatch.setattr(door, "NAME_HEADER", "x-unknown")

    async def main():
        async with serving(monkeypatch, Door(TOKEN)) as (port, _):
            with pytest.raises(Exception):  # noqa: B017, PT011
                await greeted(port)

    asyncio.run(main())
    assert "does not let the door name a session" in caplog.text


def test_without_a_token_every_program_comes_in_but_only_through_the_door(monkeypatch):
    async def main():
        async with serving(monkeypatch, Door()) as (port, inner):
            assert await greeted(port)
            assert not await greeted(inner)

    asyncio.run(main())


# ---- How the door reads the name of a session


def frame(payload, *, first=0x81):
    size = len(payload)
    length = bytes([size]) if size < 126 else b"\x7e" + size.to_bytes(2, "big")
    return bytes([first]) + length + payload


def welcome(session="sess_1", kind="runtime.welcome", pad=""):
    return json.dumps({"type": kind, "session_id": session, "pad": pad}).encode()


HEAD = b"HTTP/1.1 101 Switching Protocols\r\nupgrade: websocket\r\n\r\n"


@pytest.mark.parametrize(
    ("answer", "name"),
    [
        (HEAD + frame(welcome()), "sess_1"),
        (HEAD + frame(welcome(pad="x" * 300)), "sess_1"),
        (HEAD + frame(b"", first=0x89) + frame(welcome()), "sess_1"),
        (HEAD + frame(welcome(kind="runtime.error")), None),
        (HEAD + frame(welcome(session=7)), None),
        (HEAD + frame(b"[1]"), None),
        (HEAD + frame(b"\xff\xfe"), None),
        (HEAD + frame(welcome(), first=0x01), None),  # only a part of a message
        (HEAD + frame(welcome(), first=0xC1), None),  # packed
        (HEAD + frame(b"bye", first=0x88), None),
        (HEAD + b"\x81\x7f" + (1 << 40).to_bytes(8, "big") + b"x", None),
        (HEAD + frame(welcome())[:20], None),
        (b"HTTP/1.1 400 Bad Request\r\n\r\n" + frame(welcome()), None),
        (b"nonsense", None),
        (b"", None),
    ],
)
def test_reading_the_name_loses_no_bytes(answer, name):
    async def main():
        reader = asyncio.StreamReader()
        reader.feed_data(answer)
        reader.feed_eof()
        names = []
        read = b"".join([piece async for piece in guests.answer_of(reader, names.append)])
        assert names == ([] if name is None else [name])
        assert read + await reader.read() == answer

    asyncio.run(main())


def test_a_guest_who_left_is_forgotten():
    known = guests.Guests()
    assert known.knows("a")  # there is no door
    known.only_through_the_door()
    assert not known.knows("a")
    name = known.invite()
    assert known.knows(name)
    assert not known.knows("a")
    known.left(name)
    assert not known.knows(name)
