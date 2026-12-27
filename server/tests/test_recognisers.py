"""Speech to text by a recogniser that the operator runs. Here it is always a made-up one."""

import asyncio
import contextlib
import logging

import pytest
from made_up_vllm import KEY, MODEL, MadeUpVllm
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from maximus_server.recognisers import RecogniserError, recogniser_from, wire
from maximus_server.recognisers.vllm import VllmRecogniser
from maximus_server.settings import BadSettings, SpeechSettings

PIECE = b"\x01\x00" * 160  # 10 ms
WORDS = [(320, " Make"), (640, ""), (960, " this"), (1280, " blue")]
URL = {"MAXIMUS_SPEECH_URL": "http://127.0.0.1:8001/v1"}
FULL = {**URL, "MAXIMUS_SPEECH_MODEL": MODEL}


async def sound(pieces=6, gap=0.01):
    for _ in range(pieces):
        yield PIECE
        await asyncio.sleep(gap)


def hear(server, pieces=None, *, model=MODEL, key=None):
    """What the recogniser reported, one text after the other."""

    async def main():
        async with server.running() as url:
            recogniser = VllmRecogniser(model, url, key=key)
            async with asyncio.timeout(5):
                return [text async for text in recogniser.hear(sound() if pieces is None else pieces)]

    return asyncio.run(main())


# ---- the settings


def test_without_an_address_there_is_no_recogniser():
    assert SpeechSettings.from_env({}) is None
    assert SpeechSettings.from_env({"MAXIMUS_SPEECH_URL": " ", "MAXIMUS_SPEECH_MODEL": ""}) is None


def test_the_first_provider_is_vllm():
    found = SpeechSettings.from_env({**FULL, "MAXIMUS_SPEECH_KEY": KEY})
    assert found == SpeechSettings(FULL["MAXIMUS_SPEECH_URL"], MODEL, KEY, "vllm")
    assert KEY not in repr(found)
    assert isinstance(recogniser_from(found), VllmRecogniser)


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        ({"MAXIMUS_SPEECH_MODEL": MODEL}, "MAXIMUS_SPEECH_URL"),
        ({"MAXIMUS_SPEECH_KEY": KEY}, "MAXIMUS_SPEECH_URL"),
        (URL, "MAXIMUS_SPEECH_MODEL"),
        ({**FULL, "MAXIMUS_SPEECH_PROVIDER": "nobody"}, "vllm"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "127.0.0.1:8001"}, "http://"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "file:///etc/passwd"}, "http://"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://"}, "http://"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://h:notaport/v1"}, "http://"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://me:hunter2@h/v1"}, "MAXIMUS_SPEECH_KEY"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://h/v1?key=hunter2"}, "MAXIMUS_SPEECH_KEY"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://h/v1?"}, "only an address"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://h/v1#"}, "only an address"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://@h/v1"}, "only an address"),
        ({**FULL, "MAXIMUS_SPEECH_URL": "http://h/a b/v1"}, "only an address"),
        ({**FULL, "MAXIMUS_SPEECH_KEY": "two\r\nlines: hunter2"}, "MAXIMUS_SPEECH_KEY"),
    ],
)
def test_bad_speech_settings_are_refused_with_the_reason(env, reason):
    with pytest.raises(BadSettings, match=reason) as bad:
        recogniser_from(SpeechSettings.from_env(env))
    assert "hunter2" not in str(bad.value)


@pytest.mark.parametrize(
    ("given", "used"),
    [
        ("http://h:1/v1", "ws://h:1/v1/realtime"),
        ("https://h/v1/", "wss://h/v1/realtime"),
        ("HTTPS://h/v1", "wss://h/v1/realtime"),
        ("Https://h/v1", "wss://h/v1/realtime"),
        ("ws://h/v1", "ws://h/v1/realtime"),
        ("wss://h/v1", "wss://h/v1/realtime"),
    ],
)
def test_the_address_is_written_like_the_one_of_the_model(given, used):
    assert VllmRecogniser(MODEL, given).address(given) == used


# ---- what it hears


def test_words_arrive_while_the_sound_is_still_coming():
    server = MadeUpVllm(WORDS)
    before_the_end = []

    async def watched():
        async for piece in sound(8):
            before_the_end.append(server.ended)
            yield piece

    async def main():
        async with server.running() as url:
            seen = []
            async for text in VllmRecogniser(MODEL, url).hear(watched()):
                seen.append((text, server.ended))
            return seen

    seen = asyncio.run(main())
    assert [text for text, _ in seen] == ["Make", "Make this", "Make this blue", "Make this blue"]
    assert [ended for _, ended in seen] == [0, 0, 0, 1]
    assert server.sound == PIECE * 8


@pytest.mark.parametrize("last", [" Make this", " Make this blue."])
def test_a_last_text_that_differs_from_what_was_written_is_not_believed(last):
    with pytest.raises(RecogniserError, match="not the one that was written"):
        hear(MadeUpVllm(WORDS, last=last))


def test_a_recogniser_that_never_stops_writing_is_left():
    with pytest.raises(RecogniserError, match="too much"):
        hear(MadeUpVllm([(320, "again " * 1_000)] * 30))


def test_an_unknown_kind_of_error_is_not_repeated():
    class Talkative(MadeUpVllm):
        async def _talk(self, ws):
            await ws.send('{"type": "error", "error": "x", "code": "delete_all_my_files"}')
            await ws.wait_closed()

    with pytest.raises(RecogniserError, match=r"reported an error$"):
        hear(Talkative())


def test_the_connection_is_closed_even_if_the_one_who_listens_is_cancelled():
    async def main():
        server = MadeUpVllm(WORDS)
        async with server.running() as url:
            texts = VllmRecogniser(MODEL, url).hear(sound(500))
            await anext(texts)
            leaving = asyncio.create_task(texts.aclose())
            await asyncio.sleep(0)
            leaving.cancel()
            await asyncio.gather(leaving, return_exceptions=True)
            async with asyncio.timeout(1):
                await server.left.wait()

    asyncio.run(main())


@pytest.mark.parametrize(
    ("url", "is_open"),
    [
        ("http://127.0.0.1:8001/v1", False),
        ("ws://[::1]:8001/v1", False),
        ("http://localhost/v1", False),
        ("https://speech.example.com/v1", False),
        ("http://speech.example.com/v1", True),
        ("ws://203.0.113.5/v1", True),
    ],
)
def test_a_voice_that_others_can_listen_to_is_noticed(url, is_open):
    assert SpeechSettings(url).is_open_to_others is is_open


def test_empty_pieces_are_not_sent():
    async def pieces():
        for piece in (b"", PIECE, b"", PIECE * 4):
            yield piece

    server = MadeUpVllm(WORDS)
    assert hear(server, pieces())[-1] == "Make this blue"
    assert server.sound == PIECE * 5


def test_without_any_sound_nobody_is_asked():
    server = MadeUpVllm(WORDS)
    assert hear(server, sound(0)) == []
    assert server.connections == 0


def test_the_key_is_sent():
    assert hear(MadeUpVllm(WORDS, key=KEY), key=KEY)[-1] == "Make this blue"


# ---- when it goes wrong, the words have no end. Then nothing is done with them.


@pytest.mark.parametrize(
    ("server", "options", "reason"),
    [
        (MadeUpVllm, {"key": KEY}, "401"),
        (MadeUpVllm, {"answer": (302, {"Location": "http://127.0.0.1:9/elsewhere"})}, "302"),
        (MadeUpVllm, {"hangs_up_after": 640}, "ended"),
        (MadeUpVllm, {"quits_after": 640}, "before the sound"),
    ],
)
def test_a_text_without_its_end_is_a_failure(server, options, reason):
    with pytest.raises(RecogniserError, match=reason):
        hear(server(WORDS, **options))


def test_a_wrong_model_is_named_as_the_reason_without_repeating_what_came_back():
    with pytest.raises(RecogniserError, match="model_not_found") as bad:
        hear(MadeUpVllm(WORDS), model="org/other")
    assert "does not exist" not in str(bad.value)


def test_nobody_at_the_address():
    async def main():
        async for _ in VllmRecogniser(MODEL, "http://127.0.0.1:9/v1").hear(sound()):
            pass

    with pytest.raises(RecogniserError, match="cannot reach"):
        asyncio.run(main())


@pytest.mark.parametrize(
    "answer",
    [
        "not json",
        "[" * 100_000,
        "[1]",
        '{"type": "transcription.delta"}',
        '{"type": "transcription.done", "text": 5}',
    ],
)
def test_answers_that_nobody_can_read(answer):
    class Odd(MadeUpVllm):
        async def _talk(self, ws):
            await ws.send(answer)
            await ws.wait_closed()

    with pytest.raises(RecogniserError, match="cannot read"):
        hear(Odd())


def test_an_event_from_the_future_is_passed_over():
    class Newer(MadeUpVllm):
        async def _talk(self, ws):
            await ws.send('{"type": "transcription.mood", "mood": "good"}')
            await super()._talk(ws)

    assert hear(Newer(WORDS))[-1] == "Make this blue"


def test_a_fault_in_the_sound_ends_it():
    async def broken():
        yield PIECE
        raise RuntimeError("the track broke")

    with pytest.raises(RuntimeError, match="the track broke"):
        hear(MadeUpVllm(WORDS), broken())


def test_the_recogniser_stops_when_nobody_listens_any_more():
    server = MadeUpVllm(WORDS)

    async def main():
        async with server.running() as url:

            async def follow():
                async for _ in VllmRecogniser(MODEL, url).hear(sound(10_000)):
                    pass

            following = asyncio.create_task(follow())
            await asyncio.sleep(0.1)
            following.cancel()
            await asyncio.gather(following, return_exceptions=True)
            async with asyncio.timeout(1):
                await server.left.wait()
            return len(asyncio.all_tasks())

    asyncio.run(main())
    assert server.ended == 0


def test_a_proxy_for_something_else_does_not_get_the_sound(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy", "ws_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    assert hear(MadeUpVllm(WORDS))[-1] == "Make this blue"


def test_no_word_and_no_key_reaches_the_log(caplog):
    with caplog.at_level(logging.DEBUG):
        hear(MadeUpVllm(WORDS, key=KEY), key=KEY)
        with pytest.raises(RecogniserError):
            hear(MadeUpVllm(WORDS, hangs_up_after=640))
    ours = [record.getMessage() for record in caplog.records if record.name != "websockets.server"]
    assert not any("blue" in message or KEY in message for message in ours)


@pytest.mark.parametrize("takes_sound", [True, False])
def test_a_recogniser_that_is_stuck_is_left(monkeypatch, takes_sound):
    """Its connection stays open, and it answers every ping."""
    monkeypatch.setattr(wire, "STUCK_SECONDS", 0.2)
    loud = b"\1\2" * 200_000

    async def never(ws):
        with contextlib.suppress(ConnectionClosed):
            if takes_sound:
                async for _ in ws:
                    pass
            else:
                await asyncio.sleep(3)

    async def scene():
        async with serve(never, "127.0.0.1", 0, max_queue=1, close_timeout=0.1) as server:
            url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"
            began = asyncio.get_running_loop().time()
            with pytest.raises(RecogniserError, match="did not finish" if takes_sound else "does not take"):
                async for _ in VllmRecogniser(MODEL, url).hear(sound() if takes_sound else pieces()):
                    pass
            return asyncio.get_running_loop().time() - began

    async def pieces():
        for _ in range(40):
            yield loud

    assert 0.15 < asyncio.run(scene()) < 2.5
