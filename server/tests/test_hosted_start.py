"""From the settings to a server that asks a hosted model: the model's file, the start, and each session."""

import asyncio
import json
import logging
from dataclasses import replace
from pathlib import Path

import pytest
from hosted_stage import whole
from semafore.testing import serve_in_thread
from test_end_to_end import device
from test_model_files import JPEG
from test_model_files import TALK as SEEN

from maximus_server import __main__ as program
from maximus_server.app import Connections
from maximus_server.conversation import Conversation, Picture
from maximus_server.guests import Guests
from maximus_server.messages import READY, ready_message
from maximus_server.models import ModelError
from maximus_server.models.making import HostedInPixels, hosted_from
from maximus_server.models.openrouter import Offer, Size, cost_in, offers_from, rules_from
from maximus_server.models.profile import profile_from, read_profile
from maximus_server.runtime import Options
from maximus_server.settings import BadSettings, Hosted, Settings
from maximus_server.testing.service import KEY, MODEL, PROVIDER, Inside, MadeUpService
from maximus_server.testing.virtual import run_virtual

MODELS = Path(__file__).parents[1] / "deploy" / "models"
LIVE = {
    "request": {"chat_template_kwargs": {"thinking": False}},
    "think_tokens": 4000,
    "places": "pixels",
    "held": True,
    "tested_with": {"model": MODEL, "provider": PROVIDER, "thinking": "minimal"},
}


@pytest.mark.parametrize(
    ("file", "model", "providers", "thinking", "room"),
    [
        (
            "inkling-2-small",
            "thinkingmachines/inkling-2-small",
            ("digitalocean", "primeintellect/fast"),
            "minimal",
            4000,
        ),
        ("deepseek-v4.1-flash-1214", "deepseek/deepseek-v4.1-flash-1214", ("deepinfra/fp8",), "none", 0),
    ],
)
def test_a_model_is_asked_as_its_file_says(file, model, providers, thinking, room):
    rules = rules_from(read_profile(MODELS / f"{file}.json"), Hosted("openrouter"))
    assert (rules.model, rules.providers, rules.thinking, rules.think_tokens) == (
        model,
        providers,
        thinking,
        room,
    )


def test_settings_go_before_the_file_and_something_must_say_it():
    hosted = Hosted("openrouter", model="org/other", provider="else, more/fp8", thinking="low")
    rules = rules_from(profile_from({}), hosted)
    assert (rules.model, rules.providers, rules.thinking, rules.think_tokens) == (
        "org/other",
        ("else", "more/fp8"),
        "low",
        4000,
    )
    with pytest.raises(BadSettings, match="MAXIMUS_MODEL_PROVIDER"):
        rules_from(profile_from({}), Hosted("openrouter"))


@pytest.mark.parametrize("change", [{"thinking": "a bit"}, {"model": "../key"}, {"model": "a/b?c"}])
def test_a_file_that_makes_no_sense_stops_the_start(change):
    live = {**LIVE, "tested_with": {**LIVE["tested_with"], **change}}
    with pytest.raises(BadSettings):
        rules_from(profile_from(live), Hosted("openrouter"))


@pytest.mark.parametrize("names", ["a,a", "a b", "a?x", "../a,b"])
def test_names_of_providers_that_make_no_sense_stop_the_start(names):
    with pytest.raises(BadSettings, match="providers"):
        rules_from(profile_from(LIVE), Hosted("openrouter", provider=names))


@pytest.mark.parametrize("providers", ["a", [""], [5]])
def test_a_file_names_providers_in_a_list(providers):
    with pytest.raises(BadSettings, match="providers"):
        profile_from({**LIVE, "providers": providers})


def test_options_of_our_own_machine_are_not_sent_and_places_are_turned():
    service = MadeUpService(['click 640 400 button "Bar"'])
    model = hosted_from(
        profile_from(LIVE), Hosted("openrouter"), "https://x.example/api/v1", KEY, transport=Inside(service)
    )
    assert isinstance(model, HostedInPixels)
    text, _ = run_virtual(whole(model, SEEN))
    assert text == 'click 500 500 button "Bar"'
    assert "chat_template_kwargs" not in service.asked[0]
    assert "1280 wide" in service.texts[0]


def test_a_key_of_the_providers_own_costs_more_than_the_fee():
    assert cost_in({"cost": 0.1}) == 0.1
    assert cost_in({"cost": 0.1, "is_byok": True, "cost_details": {"upstream_inference_cost": 0.4}}) == 0.5
    assert (
        cost_in({"total_cost": 0.1, "is_byok": True, "upstream_inference_cost": 0.4}, name="total_cost")
        == 0.5
    )
    for unknown in ({}, {"cost": None}, {"cost": -1}, {"cost": True}, {"cost": 0.1, "is_byok": True}):
        assert cost_in(unknown) is None


def test_the_most_counts_pictures_and_every_byte():
    offer = Offer("x", None, {"prompt": 1.0, "completion": 10.0, "image": 5.0, "request": 7.0})
    talk = Conversation().add("user", "é", Picture(1, "image/jpeg", JPEG))
    assert offer.most(Size.of(talk), 3) == (500 + 20 + 2 + 6000) + 30 + 5 + 7


@pytest.mark.parametrize("content", [None, [], {}, {"data": None}, {"data": {"endpoints": [{}]}}])
def test_an_unreadable_list_of_prices_is_an_error(content):
    rules = rules_from(profile_from(LIVE), Hosted("openrouter"))
    with pytest.raises(ModelError):
        offers_from(content, rules)


def test_every_session_gets_a_limit_of_its_own():
    service = MadeUpService()
    model = hosted_from(
        profile_from(LIVE), Hosted("openrouter"), "https://x.example/api/v1", KEY, transport=Inside(service)
    )

    async def main():
        connections = Connections(model, None, Options(), Guests(), voice=False)
        first, second = (connections._session(None)._model for _ in range(2))
        first.hosted.account.set_aside(1.5)
        return first, second

    first, second = run_virtual(main())
    assert first.hosted.account.spent == 1.5
    assert second.hosted.account.spent == 0
    assert first.hosted.spending is second.hosted.spending is model.hosted.spending


@pytest.fixture
def started(monkeypatch, tmp_path):
    """Starts the program with settings for a made-up service, but without a door."""
    file = tmp_path / "small.json"
    file.write_text(json.dumps({"live": LIVE}))
    agents = []

    async def serve(agent, *_):
        agents.append(agent)

    monkeypatch.setattr(program.door, "serve", serve)
    monkeypatch.setattr(program.logging, "basicConfig", lambda **_: None)
    for name in ("MAXIMUS_TOKEN", "MAXIMUS_SPEECH_URL", "SEMAFORE_HOST", "PORT"):
        monkeypatch.delenv(name, raising=False)

    def start(url, **env):
        more = {
            "MAXIMUS_MODEL_FILE": str(file), "MAXIMUS_MODEL_SERVICE": "openrouter",
            "MAXIMUS_MODEL_URL": url, "MAXIMUS_MODEL_KEY": KEY, **env,
        }  # fmt: skip
        for name, value in more.items():
            monkeypatch.setenv(name, value)
        return program.main([]), agents

    return start


def with_service(service, play):
    """Runs the service in a thread's own loop, because the program runs loops of its own."""

    async def main():
        async with service.running() as url:
            return await asyncio.to_thread(play, url)

    return asyncio.run(main())


def test_the_program_starts_with_a_good_key_and_says_where_pictures_go(started, caplog):
    caplog.set_level(logging.INFO)
    service = MadeUpService()
    code, agents = with_service(service, started)
    assert (code, len(agents)) == (0, 1)
    assert "hosted service: openrouter" in caplog.text
    assert service.asked == []
    assert "/key" in service.looked


def test_the_program_does_not_start_with_a_wrong_key(started, capsys):
    code, agents = with_service(MadeUpService(key="another"), started)
    assert (code, agents) == (2, [])
    said = capsys.readouterr().err
    assert "does not accept the key" in said
    assert KEY not in said


def test_the_program_starts_while_the_service_is_away(started, caplog):
    service = MadeUpService()
    service.up = False
    code, agents = with_service(service, started)
    assert (code, len(agents)) == (0, 1)
    assert "does not answer yet" in caplog.text


@pytest.mark.parametrize("empty", [True, False])
def test_the_program_starts_with_an_empty_account_and_says_so(started, caplog, empty):
    service = MadeUpService()
    service.empty = empty
    code, agents = with_service(service, started)
    assert (code, len(agents)) == (0, 1)
    assert ("has no credit left" in caplog.text) is empty


def test_a_device_hears_which_service_gets_its_pictures():
    ours = Settings.from_env({"MAXIMUS_MODEL": "small", "MAXIMUS_MODEL_URL": "http://model:8000/v1"})
    assert ours.pictures_go_to is None
    theirs = replace(ours, model_url="https://models.example.com/api/v1", hosted=Hosted("openrouter"))
    assert theirs.pictures_go_to == "models.example.com"
    told = {"resume": "x", "resumed": False, "voice": False, "rate": 5}
    assert ready_message(1, **told, hosted=theirs.pictures_go_to)["hosted"] == "models.example.com"
    assert "hosted" not in ready_message(1, **told, hosted=ours.pictures_go_to)


@pytest.mark.parametrize(
    ("url", "told"),
    [("http://192.168.1.20:8000/v1", "192.168.1.20"), ("https://box.example/v1", "box.example")]
    + [(f"http://{here}:8000/v1", None) for here in ("127.0.0.1", "localhost", "[::1]")],
)
def test_a_device_can_hear_which_machine_has_a_model_of_ones_own(url, told):
    env = {"MAXIMUS_MODEL": "small", "MAXIMUS_MODEL_URL": url}
    assert Settings.from_env(env).pictures_go_to is None
    assert Settings.from_env({**env, "MAXIMUS_TELL_MODEL_HOST": "yes"}).pictures_go_to == told


@pytest.mark.parametrize("is_hosted", [True, False])
def test_the_app_is_told_the_host_and_nothing_else_of_the_address(tmp_path, is_hosted):
    """All the way from the settings to what a device hears, as ``maximus-server`` starts."""
    file = tmp_path / "small.json"
    file.write_text(json.dumps({"live": LIVE}))
    place = "https://models.example.com" if is_hosted else "http://model"
    env = {
        "MAXIMUS_MODEL_FILE": str(file), "MAXIMUS_MODEL_URL": f"{place}:8443/secret/v1", "MAXIMUS_MODEL_KEY": KEY,
    }  # fmt: skip
    service = {"MAXIMUS_MODEL_SERVICE": "openrouter"} if is_hosted else {}
    agent = program.agent_from(Settings.from_env({**env, **service}))

    async def scene(url):
        async with device(url) as d:
            return (await d.until(READY))[0]

    with serve_in_thread(agent) as url:
        ready = asyncio.run(scene(url))
    assert ready.get("hosted") == ("models.example.com" if is_hosted else None)
    told = json.dumps({name: said for name, said in ready.items() if name != "resume"})
    assert not any(part in told for part in (KEY, "8443", "secret"))


def test_one_setting_goes_back_to_a_machine_of_our_own(tmp_path):
    file = tmp_path / "small.json"
    file.write_text(json.dumps({"live": LIVE}))
    own = {"MAXIMUS_MODEL_FILE": str(file), "MAXIMUS_MODEL_URL": "http://model:8000/v1"}
    model = program.action_model(Settings.from_env(own))
    assert (type(model).__name__, model.name) == ("InPixelsHeld", "small")
