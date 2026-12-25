import json

import pytest

from maximus_hosting.config import Hosting
from maximus_server.models.profile import DEFAULT
from maximus_server.settings import BadSettings

BASE = {"MAXIMUS_ENTRY": "semafore", "MAXIMUS_HOSTED_MODEL": "demo"}
KEY = "-----BEGIN PUBLIC KEY-----\\nabc\\n-----END PUBLIC KEY-----"


def test_the_least_that_must_be_set():
    hosting = Hosting.from_env(BASE)
    assert (hosting.entry, hosting.model, hosting.port, hosting.idle, hosting.engines) == (
        "semafore",
        "demo",
        8765,
        None,
        (),
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"MAXIMUS_ENTRY": ""},
        {"MAXIMUS_ENTRY": "everyone"},
        {"MAXIMUS_ENTRY": "token"},
        {"MAXIMUS_ENTRY": "token", "MAXIMUS_TOKEN": "short"},
        {"MAXIMUS_TOKEN": "t" * 32},
        {"MAXIMUS_ENTRY": "grants"},
        {"MAXIMUS_ENTRY": "grants", "MAXIMUS_GRANT_KEY": "-----BEGIN PRIVATE KEY-----"},
        {"MAXIMUS_GRANT_KEY": KEY},
        {"MAXIMUS_HOSTED_MODEL": ""},
        {"MAXIMUS_HOSTED_MODEL": "../secrets"},
        {"MAXIMUS_HOSTED_MODEL": "unknown"},
        {"MAXIMUS_PLACES": "0"},
        {"MAXIMUS_PLACES": "many"},
        {"MAXIMUS_COPIES": "0"},
        {"MAXIMUS_STOP_SECONDS": "nan"},
        {"PORT": "70000"},
        {"SEMAFORE_RECORDING": "1"},
        {"SEMAFORE_TIMELINE": "content"},
        {"MAXIMUS_SPEECH_ENGINE": "nemo"},
        {"MAXIMUS_SPEECH_ENGINE": '{"command": [1]}'},
    ],
)
def test_wrong_settings_stop_the_start(changes, tmp_path):
    with pytest.raises(BadSettings) as caught:
        Hosting.from_env({**BASE, "MAXIMUS_MODELS": str(tmp_path), **changes})
    assert "short" not in str(caught.value)


def test_recording_that_is_off_is_fine():
    assert Hosting.from_env({**BASE, "SEMAFORE_RECORDING": "off"})


def test_no_secret_is_shown():
    hosting = Hosting.from_env({**BASE, "MAXIMUS_ENTRY": "token", "MAXIMUS_TOKEN": "t" * 32})
    assert "ttt" not in repr(hosting)


def test_the_model_is_one_setting(tmp_path):
    (tmp_path / "some-model.json").write_text(json.dumps({"serve": ["--max-model-len", "32768"]}))
    env = {
        **BASE,
        "MAXIMUS_HOSTED_MODEL": "some-model",
        "MAXIMUS_MODELS": str(tmp_path),
        "MAXIMUS_WEIGHTS": "/w",
    }
    (engine,) = Hosting.from_env(env).engines
    assert engine.words[:3] == ("vllm", "serve", "/w")
    assert engine.words[-2:] == ("--max-model-len", "32768")
    assert "127.0.0.1" in engine.words

    (tmp_path / "some-model.json").write_text(json.dumps({"serve": ["--x"], "gpus": 4}))
    assert Hosting.from_env(env).engines[0].words[-3:] == ("--tensor-parallel-size", "4", "--x")

    assert Hosting.from_env(env).profile == DEFAULT
    (tmp_path / "some-model.json").write_text(json.dumps({"serve": [], "live": {"places": "pixels"}}))
    assert Hosting.from_env(env).profile.places == "pixels"

    helper = {"MAXIMUS_SPEECH_ENGINE": '{"command": ["listen", "{port}"], "health": "/ok"}'}
    assert [e.name for e in Hosting.from_env({**env, **helper}).engines] == ["vision", "speech"]


@pytest.mark.parametrize(
    "text",
    ["{", "[]", '{"serve": "x"}', '{"serve": [1]}', '{"serve": [], "gpus": 0}', '{"serve": [], "live": {"placse": 1}}'],
)
def test_a_broken_model_file(tmp_path, text):
    (tmp_path / "bad.json").write_text(text)
    with pytest.raises(BadSettings):
        Hosting.from_env({**BASE, "MAXIMUS_HOSTED_MODEL": "bad", "MAXIMUS_MODELS": str(tmp_path)})
