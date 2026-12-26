"""What differs from model to model stands in a file, and is no code."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from maximus_server.__main__ import agent_from, main
from maximus_server.conversation import Conversation, Picture
from maximus_server.lines import parse_line
from maximus_server.models import End, ModelError, TakesPattern
from maximus_server.models.held import IN_PIXELS, IN_THOUSANDTHS
from maximus_server.models.making import model_from
from maximus_server.models.places import InPixelsHeld, size_of
from maximus_server.models.profile import DEFAULT, NO_THINKING, Profile, profile_from, read_live, read_profile
from maximus_server.prompt import ACTION_PROMPT
from maximus_server.recognisers import recogniser_from
from maximus_server.settings import BadSettings, Settings, SpeechSettings

URL = "http://model/v1"
PNG = (
    b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
    + (1280).to_bytes(4, "big")
    + (800).to_bytes(4, "big")
    + b"\x08\x02\0\0\0"
)
JPEG = (
    b"\xff\xd8\xff\xe0\0\x10JFIF\0\x01\x01\0\0\x01\0\x01\0\0"
    b"\xff\xc0\0\x11\x08" + (800).to_bytes(2, "big") + (1280).to_bytes(2, "big") + b"\x03\x01\x22\0"
)
TALK = Conversation().add("system", ACTION_PROMPT).add("user", "picture 1:", Picture(1, "image/png", PNG))


def asked(profile, answer="wait", refuse_patterns=False, matching=None):
    """What reaches the model server, and what comes back."""
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if refuse_patterns and "structured_outputs" in body:
            return httpx.Response(400)
        event = {"choices": [{"delta": {"content": answer}, "finish_reason": "stop"}]}
        return httpx.Response(200, content=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n".encode())

    async def main():
        model = model_from(profile, "m", URL, transport=httpx.MockTransport(handler))
        more = {"max_tokens": 50}
        pieces = (
            model.stream_matching(TALK, pattern=matching, **more) if matching else model.stream(TALK, **more)
        )
        return "".join([p async for p in pieces if not isinstance(p, End)])

    return bodies, asyncio.run(main())


def test_without_a_file_everything_is_as_it_was():
    assert profile_from({}) == DEFAULT
    [body], _ = asked(DEFAULT)
    assert body["chat_template_kwargs"] == NO_THINKING
    assert (body["temperature"], body["max_tokens"]) == (0, 50)
    assert "structured_outputs" not in body


def test_the_file_says_what_is_sent_and_how_much_room_thinking_needs():
    [body], _ = asked(profile_from({"request": {"reasoning_effort": "minimal"}, "think_tokens": 4000}))
    assert body["reasoning_effort"] == "minimal"
    assert body["max_tokens"] == 4050
    assert "chat_template_kwargs" not in body


@pytest.mark.parametrize(
    ("places", "pattern", "given"),
    [
        ("thousandths", IN_THOUSANDTHS, 'click 500 500 button "Bar"'),
        ("pixels", IN_PIXELS, 'click 640 400 button "Bar"'),
    ],
)
def test_places_and_the_held_format_belong_together(places, pattern, given):
    [body], text = asked(profile_from({"places": places, "held": True}), given)
    assert body["structured_outputs"] == {"regex": pattern}
    assert text == 'click 500 500 button "Bar"'
    assert ("1280 wide and 800 high" in body["messages"][0]["content"]) == (places == "pixels")


def test_a_server_that_takes_no_pattern_is_asked_without_one():
    bodies, text = asked(profile_from({"held": True}), refuse_patterns=True)
    assert text == "wait"
    assert ["structured_outputs" in b for b in bodies] == [True, False]


def test_a_check_keeps_its_own_pattern_whatever_the_file_says():
    for places in ("thousandths", "pixels"):
        profile = profile_from({"places": places, "held": True})
        assert isinstance(model_from(profile, "m", URL), TakesPattern)
        [body], _ = asked(profile, "yes a1", matching="yes a1")
        assert body["structured_outputs"] == {"regex": "yes a1"}


@pytest.mark.parametrize(
    "live",
    [
        {"thinking": "off"}, {"places": "inches"}, {"held": "yes"}, {"think_tokens": -1}, {"think_tokens": True},
        {"temperature": 3}, {"temperature": "0"}, {"request": []}, {"request": {"messages": []}},
        {"request": {"model": "x"}}, {"request": {"max_tokens": 5}}, {"tested_with": "x"}, [], "x", None,
    ],
)  # fmt: skip
def test_a_mistake_in_the_file_stops_the_start(live):
    with pytest.raises(BadSettings):
        profile_from(live)


def test_a_file_that_cannot_be_read_is_named(tmp_path):
    with pytest.raises(BadSettings, match="nothing-here"):
        read_profile(tmp_path / "nothing-here.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    with pytest.raises(BadSettings, match="broken"):
        read_profile(broken)
    broken.write_text("[]")
    with pytest.raises(BadSettings, match="broken"):
        read_profile(broken)


def test_the_service_of_the_exam_is_known_but_never_used_by_itself():
    """A hosted service sees the screen, so only MAXIMUS_MODEL_SERVICE may choose one."""
    live = {"places": "pixels", "tested_with": {"model": "a/b", "provider": "p/fp8"}}
    profile = profile_from(live)
    assert profile == Profile(places="pixels", tested_with=live["tested_with"])
    model = model_from(profile, "small", "http://model:8000/v1")
    assert isinstance(model, InPixelsHeld)
    assert "a/b" not in repr(vars(model))


@pytest.mark.parametrize(
    ("data", "size"), [(PNG, (1280, 800)), (JPEG, (1280, 800)), (b"", None), (b"\xff\xd8\xff", None)]
)
def test_the_size_is_read_from_the_picture(data, size):
    assert size_of(data) == size


def test_every_line_of_the_pattern_can_be_read():
    import re

    line = 'click 1279 799 button "Bar"'
    assert re.fullmatch(IN_PIXELS, line)
    assert not re.fullmatch(IN_THOUSANDTHS, line)
    parse_line('click 1000 0 button "Bar"')


# ---- the settings


def test_a_file_for_each_model_is_all_that_is_chosen(tmp_path):
    for name, live in (("fast", {"places": "pixels"}), ("careful", {"think_tokens": 9})):
        (tmp_path / f"{name}.json").write_text(json.dumps({"repository": "x/y", "live": live}))
    env = {
        "MAXIMUS_MODEL_URL": URL, "MAXIMUS_MODEL_FILE": str(tmp_path / "fast.json"),
        "MAXIMUS_CHECK_MODEL_URL": URL, "MAXIMUS_CHECK_MODEL_FILE": str(tmp_path / "careful.json"),
    }  # fmt: skip
    settings = Settings.from_env(env)
    assert (settings.model, settings.check_model) == ("fast", "careful")
    assert read_profile(settings.model_file).places == "pixels"
    assert read_profile(settings.check_model_file).think_tokens == 9
    assert agent_from(settings) is not None
    named = Settings.from_env({**env, "MAXIMUS_MODEL": "served/as-this"})
    assert named.model == "served/as-this"


def test_without_files_the_settings_mean_what_they_did():
    settings = Settings.from_env({"MAXIMUS_MODEL": "m", "MAXIMUS_MODEL_URL": URL, "MAXIMUS_CHECK_MODEL": "c"})
    assert settings.model_file is settings.check_model_file is None


def test_a_mistake_in_the_file_stops_the_server_with_a_sentence(tmp_path, capsys, monkeypatch):
    file = tmp_path / "odd.json"
    file.write_text(json.dumps({"live": {"thinking": "off"}}))
    for name, value in {"MODEL_URL": URL, "MODEL_FILE": str(file)}.items():
        monkeypatch.setenv(f"MAXIMUS_{name}", value)
    assert main(["--port", "0"]) == 2
    assert "odd.json: `live` has unknown keys: thinking" in capsys.readouterr().err


def test_a_picture_of_unknown_size_stops_a_model_that_counts_pixels():
    talk = Conversation().add("system", ACTION_PROMPT).add("user", Picture(1, "image/webp", b"RIFF"))
    model = model_from(Profile(places="pixels"), "m", URL)
    with pytest.raises(ModelError, match="size of a picture"):
        asyncio.run(anext(model.stream(talk, max_tokens=5)))


def test_warming_asks_for_one_token_only():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["max_tokens"])
        return httpx.Response(200, json={})

    for places in ("thousandths", "pixels"):
        profile = Profile(places=places, think_tokens=4000)
        asyncio.run(model_from(profile, "m", URL, transport=httpx.MockTransport(handler)).warm(TALK))
    assert seen == [1, 1]


# ---- the files that are there


DEPLOY = Path(__file__).parents[1] / "deploy"
MODELS = sorted((DEPLOY / "models").glob("*.json"))
SPEECH = sorted((DEPLOY / "speech").glob("*.json"))


@pytest.mark.parametrize("file", MODELS, ids=lambda f: f.stem)
def test_every_file_of_a_model_can_be_used(file):
    profile = read_profile(file)
    model_from(profile, file.stem, URL)
    if "--reasoning-parser" in json.loads(file.read_text())["serve"]:
        assert profile.request["chat_template_kwargs"], "a model that can think has to be told how much"


def test_the_models_that_were_tested_have_a_file_each():
    named = {read_live(file).get("tested_with", {}).get("model") for file in MODELS}
    assert {"qwen", "thinkingmachines", "deepseek", "meta"} <= {n.split("/")[0] for n in named if n}


@pytest.mark.parametrize("file", SPEECH, ids=lambda f: f.stem)
def test_every_file_of_a_speech_model_can_be_used(file):
    env = {"MAXIMUS_SPEECH_URL": URL, "MAXIMUS_SPEECH_FILE": str(file)}
    assert file.stem in recogniser_from(SpeechSettings.from_env(env)).name
