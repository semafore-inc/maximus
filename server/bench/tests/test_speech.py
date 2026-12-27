# mypy: ignore-errors
import asyncio
import math
from array import array
from contextlib import asynccontextmanager

import pytest

from bench.speech import __main__ as speech
from bench.speech import listen, sound, voices, wire
from bench.speech.hear import Heard, HearingError, NemoRealtime, Text, VllmRealtime
from bench.speech.score import compare, lost, places, words
from bench.speech.sentences import NOISES, SENTENCES
from bench.stand_in import Ear, Server, serve


@pytest.fixture(scope="session")
def folder(tmp_path_factory):
    path = tmp_path_factory.mktemp("voices")
    voices.make(path, "tones")
    return path


# ---- sound


def tone(hz, rate, ms=200, level=8000):
    return array(
        "h", (round(level * math.sin(2 * math.pi * hz * n / rate)) for n in range(rate * ms // 1000))
    )


@pytest.mark.parametrize("rate", [8000, 22050, 24000, 48000])
def test_a_tone_keeps_its_length_and_loudness_at_another_rate(rate):
    turned = sound.resampled(tone(440, rate), rate)
    assert len(turned) == pytest.approx(3200, abs=1)
    assert sound.loudness(turned) == pytest.approx(sound.loudness(tone(440, rate)), rel=0.03)


def test_tones_that_do_not_fit_are_taken_out():
    """At 16,000 a second a tone of 11,000 Hz would come back as one of 5,000."""
    assert sound.loudness(sound.resampled(tone(11000, 24000), 24000)) < 300


def test_noise_has_the_loudness_that_was_asked_for_and_is_the_same_each_time():
    for make in (sound.hiss, sound.typing, sound.hum, sound.tune):
        one = make(500, 0.05, 7)
        assert len(one) == 8000
        assert sound.loudness(one) / sound.LOUD == pytest.approx(0.05, rel=0.25), make.__name__
        assert one == make(500, 0.05, 7)


def test_silence_at_the_ends_is_cut():
    padded = sound.joined([sound.silence(100), array("h", [900, -900, 900]), sound.silence(100)])
    assert list(sound.trimmed(padded)) == [900, -900, 900]
    assert len(sound.trimmed(sound.silence(10))) == 0


# ---- the clips


def test_every_part_ends_when_the_list_says(folder):
    for clip in voices.load(folder):
        heard, rate = sound.read(folder / clip.file)
        assert rate == 16000
        assert len(clip.ends_ms) == len(clip.parts)
        if clip.text and not clip.name.endswith(("_hiss", "_typing")):
            for end in clip.ends_ms:
                at = sound.samples(end)
                assert any(heard[at - 40 : at])
                assert not any(heard[at + 1 : at + 1000])


def test_clips_are_made_once_and_a_changed_file_is_refused(tmp_path):
    asked = []

    def speak(text, lang, voice):
        asked.append(text)
        return voices.tones(text, lang, voice)

    voices.make(tmp_path, "tones", speak)
    count = len(asked)
    voices.make(tmp_path, "tones", speak)
    assert len(asked) == count > 50
    with (tmp_path / "chart.wav").open("r+b") as file:
        file.seek(5000)
        file.write(b"\x11\x22")
    with pytest.raises(ValueError, match=r"chart\.wav"):
        voices.load(tmp_path)


def test_what_is_said_covers_what_was_asked_for():
    keys = {k for s in SENTENCES for k in s.keys}
    assert {"no", "don't", "never", "other", "wait"} <= keys
    assert len({s.lang for s in SENTENCES}) >= 5
    assert {s.noise for s in SENTENCES} == {"", "hiss", "typing"}
    assert sum(n.ms for n in NOISES) >= 40_000
    names = [x.name for x in (*SENTENCES, *NOISES)]
    assert len(set(names)) == len(names)
    for s in SENTENCES:
        assert {w for k in s.keys for w in words(k)} <= set(words(s.text)), s.name
        assert s.lang in voices.ESPEAK_VOICES


# ---- counting


def test_words_are_compared_and_not_their_dress():
    assert words("Don’t send it, OK?") == words("do not send it okay") == ("do", "not", "send", "it", "okay")
    assert words("इसे लाल कर दो।") == ("इसे", "लाल", "कर", "दो")
    assert words("À droite!") == ("à", "droite")


@pytest.mark.parametrize(
    ("said", "heard", "wrong"),
    [
        ("a b c", "a b c", 0),
        ("a b c", "a c", 1),
        ("a b c", "a x b c", 1),
        ("a b", "", 2),
        ("", "a", 1),
        ("a b", "b a", 2),
    ],
)
def test_word_errors(said, heard, wrong):
    assert compare(said.split(), heard.split()).wrong == wrong


def test_a_lost_dont_is_noticed_even_when_all_else_is_right():
    said = words("don't send it yet")
    assert lost(("don't",), said, compare(said, words("Send it yet."))) == 1
    assert lost(("don't",), said, compare(said, words("do not send it"))) == 0


def test_a_word_that_turns_the_meaning_round_counts_once():
    said = words("no, don't, not that, the other one")
    assert [list(p) for p in places(("no", "don't", "not", "other"), said)] == [[1, 2], [0], [3], [6]]


def test_one_invented_word_is_not_yet_too_much():
    """The limit is one a minute, so there must be enough minutes for one to be allowed."""
    assert sum(n.ms for n in NOISES) >= 2 * 60_000


def clip(**more):
    known = {
        "name": "c", "lang": "en", "text": "open it no the other one", "keys": ("no", "other"),
        "parts": ("open it", "no", "the other one"), "ends_ms": (1000.0, 1500.0, 2500.0), "ms": 3000.0,
        "file": "", "sha256": "",
    }  # fmt: skip
    return voices.Clip(**{**known, **more})


def test_a_word_counts_when_it_is_whole():
    shown = [
        (1100, Heard("Open i", False)), (1200, Heard("Open it", False)), (1650, Heard("Open it, no", False)),
        (2600, Heard("Open it, no, the other on", False)), (3200, Heard("Open it, no, the other one.", True)),
    ]  # fmt: skip
    found = listen.judge(clip(), shown)
    assert found.word_ms == (200, 150, 700)
    assert found.final_ms == 200
    assert found.first_ms == 1100 - voices.LEAD_MS
    assert (found.wrong, found.keys, found.keys_lost, found.changed) == (0, 2, 0, 0)


def test_a_word_that_never_came_has_no_time_and_a_changed_one_is_counted():
    shown = [
        (1200, Heard("open a", False)),
        (1300, Heard("open it now", False)),
        (3100, Heard("open it the one", True)),
    ]
    found = listen.judge(clip(), shown)
    assert found.word_ms == (300, None, 600 + 0) or found.word_ms[1] is None
    assert found.keys_lost == 2
    noted = listen._changes([("a", "b", "c"), ("a", "x", "c", "d")])
    assert noted == 1


def test_words_out_of_nothing_are_counted_even_if_they_are_taken_back():
    quiet = clip(text="", parts=(), ends_ms=(), keys=(), ms=8000.0)
    found = listen.judge(quiet, [(900, Heard("Thank you.", False)), (8100, Heard("", True))])
    assert found.invented == 2
    assert listen.summary([found])["invented_a_minute"] == 15


# ---- the wire


@asynccontextmanager
async def server(folder, **more):
    ready = asyncio.Event()
    ear = Ear(folder, **more)
    port = _free_port()
    task = asyncio.create_task(serve(Server("m", None, ear), port, ready))
    await ready.wait()
    try:
        yield f"ws://127.0.0.1:{port}"
    finally:
        task.cancel()


def _free_port():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def packets(data, size=2560):
    for at in range(0, len(data), size):
        await asyncio.sleep(0)
        yield data[at : at + size]


@pytest.mark.parametrize("client", [VllmRealtime, NemoRealtime])
def test_both_protocols_bring_the_words_as_they_are_spoken(folder, client):
    clips = {c.name: c for c in voices.load(folder)}
    data = sound.as_bytes(sound.read(folder / clips["no_pie"].file)[0])

    async def run():
        async with server(folder) as url:
            return [h async for h in client("m", url).hear(packets(data), "en")]

    heard = asyncio.run(run())
    assert heard[0] == Heard("make it a pie chart", False)
    assert heard[-1] == Heard("make it a pie chart no a bar chart", True)
    assert sum(h.final for h in heard) == 1


def test_a_server_that_does_not_know_the_model_is_an_error(folder):
    async def run():
        async with server(folder) as url:
            return [h async for h in VllmRealtime("other", url).hear(packets(bytes(25600)), "en")]

    with pytest.raises(HearingError, match="model_not"):
        asyncio.run(run())


def test_nobody_there_and_no_websocket_there(folder):
    async def nobody():
        return [h async for h in NemoRealtime("m", "ws://127.0.0.1:9").hear(packets(b""), "en")]

    with pytest.raises(HearingError, match="no connection"):
        asyncio.run(nobody())

    async def wrong_path():
        async with server(folder) as url:
            await wire.connect(f"{url}/elsewhere")

    with pytest.raises(wire.Closed, match="no WebSocket"):
        asyncio.run(wrong_path())


def test_a_recogniser_that_never_finishes_costs_one_clip_and_not_the_run(folder):
    async def silent(reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        key = next(line.split(": ")[1] for line in head.split("\r\n") if line.startswith("Sec-WebSocket-Key"))
        writer.write(f"HTTP/1.1 101 X\r\nSec-WebSocket-Accept: {wire.accept_key(key)}\r\n\r\n".encode())
        await reader.read()
        writer.close()

    async def run():
        port = _free_port()
        async with await asyncio.start_server(silent, "127.0.0.1", port):
            recogniser = NemoRealtime("m", f"ws://127.0.0.1:{port}", patience=0.1)
            return [h async for h in recogniser.hear(packets(bytes(5120)), "en")]

    with pytest.raises(HearingError, match="did not come"):
        asyncio.run(run())


@pytest.mark.parametrize("size", [0, 1, 125, 126, 65535, 65536, 200_000])
@pytest.mark.parametrize("masked", [True, False])
def test_frames_of_every_size_arrive_whole(size, masked):
    data = bytes(n % 251 for n in range(size))

    async def run():
        reader = asyncio.StreamReader(limit=2**20)
        reader.feed_data(wire.frame(wire.BINARY, data, masked=masked))
        return await wire.Socket(reader, None, client=True).receive()

    assert asyncio.run(run()) == data


# ---- playing


def test_a_clip_is_played_as_fast_as_it_is_spoken_and_timed(folder):
    clips = {c.name: c for c in voices.load(folder)}

    async def run():
        async with server(folder) as url:
            began = asyncio.get_running_loop().time()
            found = await listen.listen(clips["not_send"], folder, NemoRealtime("m", url))
            return found, asyncio.get_running_loop().time() - began

    found, took = asyncio.run(run())
    assert took >= clips["not_send"].ms / 1000
    assert found.error == ""
    assert found.wrong == found.keys_lost == 0
    # The made-up ear waits 160 ms, and a packet lasts 80 ms.
    assert 150 < found.word_ms[0] < 400
    assert -5 < found.final_ms < 300


def test_with_many_at_once_everybody_says_something_else(folder):
    clips = voices.load(folder)
    found = listen.rounds(clips)
    assert [r.sessions for r in found] == [1, 2, 4, 8]
    assert set(found[0].clips) == {c.name for c in clips}
    for chosen in found[1:]:
        assert len(chosen.clips) >= 10
        for at in range(len(chosen.clips) - chosen.sessions):
            together = chosen.clips[at : at + chosen.sessions]
            assert len(set(together)) == chosen.sessions


def test_results_that_are_there_are_not_measured_again(folder):
    clips = voices.load(folder)
    chosen = listen.Round(2, ("not_send", "stop", "not_send"))
    kept = {}

    async def run():
        async with server(folder) as url:
            await listen.play_round(
                chosen,
                clips,
                folder,
                NemoRealtime("m", url),
                kept.__setitem__,
                skip=lambda k: k == "2/0/not_send",
            )

    asyncio.run(run())
    assert set(kept) == {"2/1/stop", "2/2/not_send"}
    assert all(not r.error for r in kept.values())


def test_a_careless_ear_shows_in_the_numbers(folder):
    clips = {c.name: c for c in voices.load(folder)}

    async def run():
        async with server(folder, careless=True) as url:
            ears = NemoRealtime("m", url)
            return await asyncio.gather(
                *(listen.listen(clips[n], folder, ears) for n in ("not_send", "silence"))
            )

    found = listen.summary(asyncio.run(run()))
    assert found["keys_lost"] == 1
    assert found["invented_a_minute"] > 0


def test_a_word_is_timed_wherever_it_stands_at_that_moment():
    clip = voices.Clip(
        "x", "en", "make it blue please", (), ("make it blue", "please"), (500, 900), 1500, "", ""
    )
    shown = [
        (700.0, Heard("may kit it blue", False)),  # one word too many, put right at the end
        (1000.0, Heard("may kit it blue please", False)),
        (1700.0, Heard("make it blue please", True)),
    ]
    assert listen.judge(clip, shown).word_ms == (200.0, 100.0)


@pytest.mark.parametrize(
    ("one", "two"),
    [("ne l' envoie pas", "ne l'envoie pas"), ("a barchart", "a bar chart"), ("क\u200dर दो", "कर दो")],
)
def test_the_same_words_written_otherwise(one, two):
    assert words(one) == words(two)


def test_a_word_that_is_said_twice_is_timed_twice():
    text, parts = "a pie chart no a bar chart", ("a pie chart", "no", "a bar chart")
    clip = voices.Clip("x", "en", text, (), parts, (500, 900, 1500), 2000, "", "")
    shown = [
        (600.0, Heard("a pie chart", False)),
        (1000.0, Heard("a pie chart no", False)),
        (1200.0, Heard("a pie chart no a", False)),
        (1700.0, Heard(text, True)),
    ]
    assert listen.judge(clip, shown).word_ms == (100.0, 100.0, 200.0)


def test_a_word_after_one_that_was_left_out_is_in_time():
    clip = voices.Clip(
        "x", "en", "turn it blue please", (), ("turn it blue", "please"), (500, 900), 1500, "", ""
    )
    shown = [(700.0, Heard("turn blue", False)), (1000.0, Heard("turn blue please", True))]
    assert listen.judge(clip, shown).word_ms == (200.0, 100.0)


def test_nemo_may_finish_a_part_and_go_on():
    """After a pause, it does so by itself. What came then used to be lost."""
    about = "conversation.item.input_audio_transcription"
    text = Text()
    for message in (
        {"type": f"{about}.delta", "delta": "write to"},
        {"type": f"{about}.completed", "transcript": "Write to Sam."},
        {"type": f"{about}.delta", "delta": "but do"},
        {"type": f"{about}.completed", "transcript": "But do not send it."},
        {"type": "input_audio_buffer.committed"},
    ):
        text = NemoRealtime("m", "ws://x")._read(message, text)
    assert text == Text("Write to Sam. But do not send it.", over=True)


def test_nobody_spoke_so_there_is_no_first_text():
    assert listen.judge(clip(text="", parts=(), ends_ms=()), [(1100, Heard("oh", True))]).first_ms is None


def test_one_command_times_a_recogniser_that_runs(folder, capsys):
    async def run():
        async with server(folder) as url:
            await speech.measure(url, "nemo-realtime", "m", folder, repeats=1, only=("not_send",))

    asyncio.run(run())
    shown = capsys.readouterr().out
    assert "First sound to first text" in shown
    assert "End of the sound to the final text" in shown
