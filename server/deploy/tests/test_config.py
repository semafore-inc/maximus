import json
from pathlib import Path

import pytest

from maximus_hosting.config import Hosting
from maximus_hosting.server import _options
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


def test_the_model_judges_doubtful_steps_only_if_that_is_switched_on():
    name = "MAXIMUS_ASK_ABOUT_INTENT"
    for text, on in (("", False), ("no", False), ("yes", True)):
        assert _options(Hosting.from_env({**BASE, name: text})).ask_about_intent is on
        assert _options(Hosting.from_env({**SERVED, "MAXIMUS_MODEL_KEY": "k", name: text})).ask_about_intent is on
    with pytest.raises(BadSettings, match=name):
        Hosting.from_env({**BASE, name: "sometimes"})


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

    helper = {"MAXIMUS_SPEECH_ENGINE": '{"command": ["listen", "{port}"], "health": "/ok"}'}
    assert [e.name for e in Hosting.from_env({**env, **helper}).engines] == ["vision", "speech"]


SERVED = {
    **BASE,
    "MAXIMUS_HOSTED_MODEL": "inkling-2-small",
    "MAXIMUS_MODELS": str(Path(__file__).parents[1] / "models"),
    "MAXIMUS_MODEL_SERVICE": "openrouter",
}


def test_a_hosted_model_needs_no_engine_and_reads_nothing_ahead(tmp_path):
    (tmp_path / "model-key").write_text("a-secret-key\n")
    env = {**SERVED, "MAXIMUS_MODEL_KEY_FILE": str(tmp_path / "model-key")}
    hosting = Hosting.from_env(env)
    service = hosting.service
    assert hosting.engines == ()
    assert (service.url, service.key) == ("https://openrouter.ai/api/v1", "a-secret-key")
    assert service.pictures_go_to == "openrouter.ai"
    assert (service.reads_ahead, hosting.slow) == (False, 60)
    assert "a-secret" not in repr(hosting)
    assert Hosting.from_env({**env, "MAXIMUS_READ_AHEAD": "yes"}).service.reads_ahead
    # The same file of the model runs on our own GPU as soon as the service is not set.
    own = {k: v for k, v in env.items() if not k.startswith("MAXIMUS_MODEL_")}
    assert [engine.name for engine in Hosting.from_env(own).engines] == ["vision"]
    assert Hosting.from_env(own).profile.places == "pixels"


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"MAXIMUS_MODEL_KEY_FILE": "/no/such/file"},
        {"MAXIMUS_MODEL_KEY": "k", "MAXIMUS_HOSTED_MODEL": "demo"},
        {"MAXIMUS_MODEL_KEY": "k", "MAXIMUS_HOSTED_MODEL": "holo4-35b-fp8"},
        {"MAXIMUS_MODEL_KEY": "k", "MAXIMUS_READ_AHEAD": "often"},
        {"MAXIMUS_MODEL_KEY": "k", "MAXIMUS_MODEL_URL": "http://elsewhere.example/v1"},
        {"MAXIMUS_MODEL_SERVICE": "", "MAXIMUS_MODEL_URL": "https://openrouter.ai/api/v1"},
        {"MAXIMUS_MODEL_SERVICE": "", "MAXIMUS_MODEL_USD_PER_DAY": "5"},
    ],
)
def test_wrong_settings_of_a_hosted_model_stop_the_start(changes):
    with pytest.raises(BadSettings):
        Hosting.from_env({**SERVED, **changes})


def test_no_file_can_remember_the_costs_where_no_folder_lasts(tmp_path):
    env = {**SERVED, "MAXIMUS_MODEL_KEY": "k", "MAXIMUS_MODEL_SPENT_FILE": str(tmp_path / "spent.json")}
    with pytest.raises(BadSettings, match="no folder lasts"):
        Hosting.from_env({**env, "MAXIMUS_ENTRY": "semafore"})
    assert Hosting.from_env({**env, "MAXIMUS_ENTRY": "token", "MAXIMUS_TOKEN": "t" * 32}).service


@pytest.mark.parametrize("text", ["{", "[]", '{"serve": "x"}', '{"serve": [1]}', '{"serve": [], "gpus": 0}'])
def test_a_broken_model_file(tmp_path, text):
    (tmp_path / "bad.json").write_text(text)
    with pytest.raises(BadSettings):
        Hosting.from_env({**BASE, "MAXIMUS_HOSTED_MODEL": "bad", "MAXIMUS_MODELS": str(tmp_path)})
