""" "This one", said into the microphone: words get their place on the clock of the pictures and the pointer."""

import asyncio
import time
from types import SimpleNamespace

import pytest
import semafore as sf
from semafore.testing import serve_in_thread
from stage import play
from test_live_speech import needs_live, run

from maximus_server import messages as m
from maximus_server.app import build_agent
from maximus_server.joining import Part
from maximus_server.models.scripted import ScriptedModel
from maximus_server.recognisers import Spoken
from maximus_server.seeing import DeviceClock
from maximus_server.speech import LiveSpeech, SoundClock, _Recognised, transcriber_of
from maximus_server.testing.virtual import run_virtual


def test_the_device_clock_is_known_from_its_quickest_message():
    clock = DeviceClock()
    assert clock.at(5.0) is None
    clock.saw(1_000, now=11.30)  # 300 ms on the way
    clock.saw(2_000, now=12.01)
    clock.saw(3_000, now=13.20)
    assert clock.at(12.51) == 2_500
    assert clock.at(0.0) == 0  # before the device counted
    clock.forget()
    assert clock.at(12.51) is None


def test_a_word_is_placed_by_the_sound_that_arrived_with_it():
    async def main():
        clock = SoundClock()

        async def pieces():
            for _ in range(5):
                await asyncio.sleep(0.1)
                yield bytes(3_200)  # 0.1 s

        class Speech:
            sample_rate, audio_start, track_id, utterance = 16_000, 2.0, "mic", 1
            context = SimpleNamespace(session_id="s")

            def __aiter__(self):
                return pieces()

        begin = asyncio.get_running_loop().time()
        speech = clock.follow(Speech())
        assert speech.utterance == 1
        assert [len(piece) async for piece in speech] == [3_200] * 5
        word = SimpleNamespace(text="this", start=2.25)
        assert clock.place("s", 1, [word]) == (("this", pytest.approx(begin + 0.25)),)
        assert clock.place("s", 2, [word]) == ()

    run_virtual(main())


def test_only_the_last_speeches_are_remembered():
    clock = SoundClock()
    for number in range(1_000):
        clock.note("s", number, 1.0)
    assert len(clock) <= 200
    assert clock.place("s", 999, [SimpleNamespace(text="this", start=1.0)]) == (("this", 2.0),)


def meant(stage):
    text = stage.heard_by_model()
    return [line for line in text.splitlines() if "point" in line.lower()]


def point(s, x, y):
    s.session.pointer(m.Pointer(1, int(asyncio.get_running_loop().time() * 1000), 1, x, y))


def asked(s):
    s.session.control(m.Control(1, "asked", 1))


def test_this_one_from_the_microphone_is_where_the_pointer_was():
    async def scene(s):
        asked(s)
        now = asyncio.get_running_loop().time
        point(s, 200, 300)
        await asyncio.sleep(1.0)
        said = now()
        await asyncio.sleep(0.6)
        point(s, 900, 900)  # the hand moves on before the words are known
        await asyncio.sleep(0.4)
        words = (("make", said - 0.3), ("this", said), ("blue", said + 0.4))
        s.session.spoken(Part("mic", 1, "make this blue", "final", words))

    s = play(scene, ["done"])
    assert "200" in "".join(meant(s))
    assert "900" not in "".join(meant(s))


def test_words_whose_times_do_not_fit_the_text_are_not_guessed():
    async def scene(s):
        asked(s)
        point(s, 200, 300)
        await asyncio.sleep(0.5)
        now = asyncio.get_running_loop().time()
        s.session.spoken(Part("mic", 1, "make this blue", "final", (("this", now),)))

    assert "200" not in "".join(meant(play(scene, ["done"])))


def test_a_sentence_in_two_pieces_keeps_the_times_of_both():
    async def scene(s):
        asked(s)
        point(s, 200, 300)
        await asyncio.sleep(0.5)
        now = asyncio.get_running_loop().time
        s.session.spoken(Part("mic", 1, "move this", "gap", (("move", now() - 0.4), ("this", now() - 0.2))))
        await asyncio.sleep(0.5)
        point(s, 800, 700)
        await asyncio.sleep(0.3)
        s.session.spoken(Part("mic", 2, "over there", "live", (("over", now() - 0.1), ("there", now()))))
        await asyncio.sleep(0.1)
        s.session.spoken(Part("mic", 2, "over there", "gap", (("over", now() - 0.2), ("there", now() - 0.1))))
        s.session.spoken(Part("mic", 2, "move this over there", "over"))
        words = s.session._transcript.get("speech-1").words
        assert [w.text for w in words] == ["move", "this", "over", "there"]
        assert all(w.at is not None for w in words)

    play(scene, ["done"])


class Hears:
    """Writes the same sentence down each time, half a second after its first sound that is not silence."""

    name, sample_rate = "made-up", 16_000

    async def hear(self, sound):
        heard = b""
        async for piece in sound:
            heard += piece
            begin = (len(heard) - len(heard.lstrip(b"\0"))) / 32_000
            if len(heard) / 32_000 >= begin + 0.5:
                yield Spoken("this one", (("this", begin, begin + 0.2), ("one", begin + 0.2, begin + 0.5)))


@pytest.mark.parametrize("audio_start", [0.0, 2.0])
def test_the_times_of_a_recogniser_are_handed_on_from_the_start_of_the_speech(monkeypatch, audio_start):
    """semafore adds the place of the speech on the track. This also runs with one that has no live speech."""
    for name in ("Heard", "Word"):
        monkeypatch.setattr(
            sf.models, name, lambda *a, **fields: SimpleNamespace(a=a, **fields), raising=False
        )

    class Speech:
        async def __aiter__(self):
            yield b"\1" * 16_000

    Speech.audio_start = audio_start

    async def main():
        return [heard async for heard in _Recognised(Hears()).stream(Speech())]

    [heard] = asyncio.run(main())
    assert heard.pending == "this one"
    assert [word.a for word in heard.words] == [("this", 0.0, 0.2), ("one", 0.2, 0.5)]


@needs_live
def test_the_second_sentence_on_a_track_has_the_right_times_too():
    """Through the real semafore. A word that is placed too late belongs to where the hand went next."""
    placed, spoken = [], []

    class Noted(LiveSpeech):
        def _part(self, ctx, transcript, state):
            part = super()._part(ctx, transcript, state)
            placed.append(part)
            return part

    async def scene(d):
        for _ in range(2):
            spoken.append(time.monotonic())
            await d.talk(1_000)

    model = ScriptedModel((), then="wait", first=0.0, per_piece=0.0)
    run(serve_in_thread(build_agent(model, speech=Noted(transcriber_of(Hears())))), scene)
    first, second = ({p.number: p for p in placed if p.words}[number] for number in (1, 2))
    for part, began in zip((first, second), spoken, strict=True):
        assert [word for word, _ in part.words] == ["this", "one"]
        assert part.words[0][1] == pytest.approx(began, abs=0.2)


@needs_live
def test_live_speech_tells_when_each_word_was_said():
    parts = []
    source = LiveSpeech(transcriber_of(SimpleNamespace(name="x", sample_rate=16_000, hear=None)))
    source._clock.note("s", 1, 10.0)
    over = source.options(lambda _ctx, part: parts.append(part), lambda *_: True)["speech_turns"]
    word = SimpleNamespace(text="this", start=1.5)
    transcript = SimpleNamespace(track_id="mic", utterance=1, text="this", words=(word,))
    asyncio.run(over(SimpleNamespace(session_id="s"), transcript))
    assert parts == [Part("s", 1, "this", "over", (("this", 11.5),))]
