"""Settings, the command, and speech that arrives only when it is finished."""

import asyncio
from types import SimpleNamespace

import pytest

from maximus_server import __main__ as command
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.joining import OneSpeech
from maximus_server.settings import BadSettings, Door, Settings
from maximus_server.speech import PAUSE_S, FinishedSpeech

ACTION = {"MAXIMUS_MODEL": "org/m", "MAXIMUS_MODEL_URL": "http://127.0.0.1:8000/v1"}


def test_one_model_does_both_jobs_unless_another_is_named():
    assert Settings.from_env(ACTION) == Settings("org/m", "http://127.0.0.1:8000/v1")
    two = Settings.from_env({**ACTION, "MAXIMUS_CHECK_MODEL": "org/c", "MAXIMUS_MODEL_KEY": "k"})
    assert (two.check_model, two.check_model_url, two.check_model_key) == (
        "org/c",
        ACTION["MAXIMUS_MODEL_URL"],
        "k",
    )


def test_a_key_is_not_sent_to_another_server_or_printed():
    found = Settings.from_env(
        {**ACTION, "MAXIMUS_MODEL_KEY": "hunter2", "MAXIMUS_CHECK_MODEL": "org/c",
         "MAXIMUS_CHECK_MODEL_URL": "http://elsewhere/v1"}
    )  # fmt: skip
    assert found.check_model_key is None
    assert "hunter2" not in repr(found)


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"MAXIMUS_MODEL": "org/m"},
        {**ACTION, "MAXIMUS_MODEL_URL": "127.0.0.1:8000"},
        {**ACTION, "MAXIMUS_CHECK_MODEL_URL": "http://elsewhere/v1"},
    ],
)
def test_bad_settings(env):
    with pytest.raises(BadSettings):
        Settings.from_env(env)


@pytest.fixture
def started(monkeypatch):
    calls = []

    async def serve(_agent, host, port, door):
        calls.append((host, port, door))

    monkeypatch.setattr(command.door, "serve", serve)
    for name in ("MAXIMUS_MODEL", "MAXIMUS_MODEL_URL", "MAXIMUS_CHECK_MODEL", "MAXIMUS_TOKEN", "SEMAFORE_HOST",
                 "MAXIMUS_ALLOW_EVERYONE", "PORT", "MAXIMUS_SPEECH_URL", "MAXIMUS_SPEECH_MODEL",
                 "MAXIMUS_SPEECH_KEY", "MAXIMUS_SPEECH_PROVIDER"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    return calls


def test_the_demo_needs_no_settings(started):
    assert command.main(["--demo", "--port", "9000"]) == 0
    assert started == [("127.0.0.1", 9000, Door())]


def test_without_a_model_it_says_what_is_missing(started, capsys):
    assert command.main([]) == 2
    assert started == []
    assert "MAXIMUS_MODEL_URL" in capsys.readouterr().err


def test_with_two_models(started, monkeypatch):
    for name, value in {**ACTION, "MAXIMUS_CHECK_MODEL": "org/c"}.items():
        monkeypatch.setenv(name, value)
    assert command.main([]) == 0
    assert len(started) == 1


def test_finished_speech_becomes_one_final_update():
    said, attached = ["  make it blue "], []

    async def transcribe(_utterance):
        return said[0]

    agent = SimpleNamespace(transcriber=attached.append)
    heard = []
    began = []
    FinishedSpeech(transcribe).attach(
        agent, lambda _ctx, update: heard.append(update), lambda *speech: began.append(speech) or True
    )
    ctx = SimpleNamespace(session_id="s")
    utterance = SimpleNamespace(track_id="mic", start=1.5, duration=2.0)
    asyncio.run(attached[0](ctx, utterance))
    said[0] = " "
    asyncio.run(attached[0](ctx, utterance))
    speech = OneSpeech()
    updates = [speech.take(part, 0.0).update for part in heard]
    assert [(u.text, u.final) for u in updates] == [("make it blue", True)]
    assert began == [("s", 1500, 2.0 + PAUSE_S)] * 2


def test_an_agent_can_be_built_with_finished_speech():
    async def transcribe(_utterance):
        return ""

    assert build_agent(demo_model(), speech=FinishedSpeech(transcribe)).name == "maximus"
