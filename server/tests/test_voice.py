"""The server's own command with and without a recogniser, and what it tells the app about that."""

import asyncio
import logging
from importlib.metadata import version

import pytest
from made_up_vllm import KEY, MODEL, MadeUpVllm
from semafore.testing import serve_in_thread
from test_end_to_end import YES, device, follow
from test_live_speech import Talker, needs_live
from test_start import ACTION, started  # noqa: F401  a fixture

from maximus_server import __main__ as command
from maximus_server import messages as m
from maximus_server import newer
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.models.scripted import ScriptedModel
from maximus_server.recognisers.vllm import VllmRecogniser
from maximus_server.speech import FinishedSpeech, LiveSpeech, transcriber_of

SPEECH = {"MAXIMUS_SPEECH_URL": "http://127.0.0.1:8001/v1", "MAXIMUS_SPEECH_MODEL": MODEL}


def ready(speech):
    async def main(url):
        async with device(url) as d:
            return (await d.until(m.READY))[0]

    with serve_in_thread(build_agent(demo_model(), speech=speech)) as url:
        return asyncio.run(main(url))


def test_the_app_is_told_that_nobody_can_hear_it():
    assert ready(None)["voice"] is False


def test_the_app_is_told_that_it_can_send_sound():
    async def transcribe(_utterance):
        return ""

    assert ready(FinishedSpeech(transcribe))["voice"] is True


def test_the_app_is_told_when_hearing_stops_and_starts():
    async def transcribe(_utterance):
        return ""

    source = FinishedSpeech(transcribe)

    async def main(url):
        async with device(url) as d:
            await d.until(m.READY)
            source.works = False
            await d.until(m.VOICE)
            source.works = True
            await d.until(m.VOICE, 2)
            await asyncio.sleep(1.2)  # and then nothing more
            return d.of(m.VOICE), len(d.of(m.READY))

    with serve_in_thread(build_agent(demo_model(), speech=source)) as url:
        told, readies = asyncio.run(main(url))
    assert [t["voice"] for t in told] == [False, True]
    assert all(t["v"] == 1 and isinstance(t["epoch"], int) for t in told)
    assert readies == 1


@pytest.fixture
def built(monkeypatch, started):  # noqa: F811
    """The speech source that the command gave to the agent."""
    sources = []

    def build(model, *, speech=None, **options):
        sources.append(speech)
        return build_agent(model, speech=speech, **options)

    monkeypatch.setattr(command, "build_agent", build)
    for name, value in ACTION.items():
        monkeypatch.setenv(name, value)
    return sources


@pytest.mark.parametrize("args", [[], ["--demo"]])
def test_without_a_recogniser_the_command_starts_without_voice(built, caplog, args):
    with caplog.at_level(logging.INFO):
        assert command.main(args) == 0
    assert built == [None]
    assert "MAXIMUS_SPEECH_URL" in caplog.text


@needs_live
@pytest.mark.parametrize("args", [[], ["--demo"]])
def test_with_a_recogniser_the_command_uses_it(built, monkeypatch, caplog, args):
    for name, value in SPEECH.items():
        monkeypatch.setenv(name, value)
    assert command.main(args) == 0
    assert isinstance(built[0], LiveSpeech)


@pytest.mark.parametrize(("url", "warned"), [("http://127.0.0.1:1/v1", 0), ("http://example.com/v1", 1)])
def test_the_operator_is_warned_that_the_voice_is_not_encrypted(built, monkeypatch, caplog, url, warned):
    for name, value in {**SPEECH, "MAXIMUS_SPEECH_URL": url, "MAXIMUS_SPEECH_KEY": KEY}.items():
        monkeypatch.setenv(name, value)
    assert command.main([]) == 0
    assert caplog.text.count("has no encryption") == warned
    assert KEY not in caplog.text


def test_an_older_semafore_starts_without_voice_and_says_why(built, monkeypatch, caplog):
    monkeypatch.setattr(newer, "HAS_LIVE_SPEECH", False)
    for name, value in {**SPEECH, "MAXIMUS_SPEECH_KEY": KEY}.items():
        monkeypatch.setenv(name, value)
    assert command.main([]) == 0
    assert built == [None]
    assert f"live speech needs a newer semafore than the installed {version('semafore')}" in caplog.text
    assert KEY not in caplog.text


@pytest.mark.parametrize("live", [True, False])
def test_wrong_speech_settings_stop_the_command_whatever_semafore_is_installed(
    built, monkeypatch, capsys, live
):
    monkeypatch.setattr(newer, "HAS_LIVE_SPEECH", live)
    monkeypatch.setenv("MAXIMUS_SPEECH_URL", SPEECH["MAXIMUS_SPEECH_URL"])
    assert command.main([]) == 2
    assert built == []
    assert "MAXIMUS_SPEECH_MODEL" in capsys.readouterr().err


# ---- from the microphone to the step, with a made-up recogniser behind a real connection


def through_the_microphone(recognised, scene, then=follow, *, key=None):
    async def main():
        async with recognised.running() as address:
            speech = LiveSpeech(transcriber_of(VllmRecogniser(MODEL, address, key=key)))
            checker = ScriptedModel((), then=YES, first=0.02)
            model = ScriptedModel((), then=then, first=0.03, per_piece=0.002)
            server = serve_in_thread(build_agent(model, check_model=checker, speech=speech))
            url = await asyncio.to_thread(server.__enter__)
            try:
                async with device(url, make=Talker, needs=("audio.input",)) as d:
                    d.show()
                    await scene(d)
                    return d
            finally:
                await asyncio.to_thread(server.__exit__, None, None, None)

    return asyncio.run(main())


@needs_live
def test_a_step_starts_while_the_person_is_still_speaking():
    ended = []

    async def scene(d):
        ended.append(await d.talk(2_500))
        await d.until(m.SAY)

    words = [(9_600, " Make this"), (19_200, " a bar"), (22_400, " chart"), (60_000, " please")]
    recognised = MadeUpVllm(words, key=KEY)
    d = through_the_microphone(recognised, scene, key=KEY)
    steps = [(at, a["target"]["label"]) for at, topic, a in d.events if topic == m.ACTION]
    assert [label for _, label in steps] == ["Bar"]
    assert steps[0][0] < ended[0] - 300
    assert d.of(m.READY)[0]["voice"] is True
    assert recognised.ended == 1


@needs_live
def test_nothing_is_done_with_words_whose_end_the_recogniser_lost(caplog):
    async def scene(d):
        await d.talk(1_500)
        await d.until(m.SAY)
        await asyncio.sleep(1)

    recognised = MadeUpVllm([(9_600, " Delete the files")], hangs_up_after=16_000)
    d = through_the_microphone(recognised, scene, then='click 5 5 button "Delete files"\ndone')
    assert d.of(m.ACTION) == []
    assert d.of(m.TASK)[-1]["state"] == "asking"
    assert "say it again" in d.of(m.SAY)[0]["text"]
    assert "speech was lost" in caplog.text
    assert "Delete the files" not in caplog.text


@needs_live
def test_words_of_a_sentence_that_stop_ended_are_not_the_next_request():
    """The recogniser is slow: the first word comes only after the person has pressed Stop."""

    async def scene(d):
        talk = asyncio.create_task(d.talk(1_500))
        await asyncio.sleep(0.6)
        d.epoch = 2
        d.send(m.CONTROL_TRACK, event="stop")
        d.ask += 1
        d.send(m.CONTROL_TRACK, event="asked", ask=d.ask)  # before the first word of the stopped sentence
        await talk
        await d.sound(1_500)
        await d.sound(1_000, speech=False)
        await d.until(m.SAY)

    recognised = MadeUpVllm()
    talks = iter([[(38_000, "make this a pie chart")], [(9_600, "make this a bar chart")]])
    talked = recognised._talk

    async def one_after_the_other(ws):
        recognised.words = next(talks)
        await talked(ws)

    recognised._talk = one_after_the_other
    d = through_the_microphone(recognised, scene)
    assert [a["target"]["label"] for a in d.of(m.ACTION)] == ["Bar"]
    assert {a["ask"] for a in d.of(m.ACTION)} == {2}
