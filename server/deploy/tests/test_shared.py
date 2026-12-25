import asyncio
import json
from pathlib import Path

import httpx
import pytest

from maximus_hosting.shared import Places, SaltedVllm, SharedModel, salted
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End, ModelError
from maximus_server.models.making import model_from
from maximus_server.models.places import InPixels
from maximus_server.models.profile import read_profile
from maximus_server.models.scripted import ScriptedModel
from maximus_server.models.vllm import VllmModel


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


async def read(model, talk=Conversation().add("user", "hi")):  # noqa: B008
    return [piece async for piece in model.stream(talk, max_tokens=10)]


def test_answers_pass_through(run):
    pieces = run(read(SharedModel(ScriptedModel(["click 1 2\n"]))))
    assert "".join(p for p in pieces if isinstance(p, str)) == "click 1 2\n"
    assert isinstance(pieces[-1], End)


def test_a_stop_breaks_off_a_silent_model_at_once(run):
    async def scene():
        model = SharedModel(ScriptedModel(["never"], first=60))
        reading = asyncio.create_task(read(model))
        await asyncio.sleep(0.05)
        assert model.quiet_for() == 0
        model.stop()
        with pytest.raises(ModelError, match="stopping"):
            await reading
        with pytest.raises(ModelError, match="stopping"):
            await read(model)
        with pytest.raises(ModelError, match="stopping"):
            await model.warm(Conversation())

    run(scene(), 2)


def test_a_cancelled_request_counts_as_over(run):
    async def scene():
        model = SharedModel(ScriptedModel(["never"], first=60))
        reading = asyncio.create_task(read(model))
        await asyncio.sleep(0.02)
        reading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reading
        await asyncio.sleep(0.02)
        assert model.quiet_for() > 0

    run(scene(), 2)


def slow_model(run, took, times=5):
    clock = Clock()

    class Slow:
        name = "slow"

        async def stream(self, _talk, *, max_tokens):
            clock.now += took
            yield "x"

    model = SharedModel(Slow(), clock)
    for _ in range(times):
        run(read(model))
    return model, clock


def test_places_run_out(run):
    model, _ = slow_model(run, 0.1)
    places = Places(2, slow=1.0, model=model)
    assert places.free
    places.taken = 2
    assert not places.free
    assert places.report(serving=True) == {
        "schema": "semafore_engine_load_v1",
        "enabled": True,
        "active_streams": 2,
        "capacity_streams": 2,
        "accepting": False,
    }


def test_a_slow_model_takes_nobody_new_until_it_is_quick_again(run):
    model, clock = slow_model(run, 1.5)
    places = Places(8, slow=1.0, model=model)
    assert places.free  # nobody is here who could be kept waiting
    places.taken = 2
    assert not places.free
    clock.now += 60
    assert places.free
    assert places.report(serving=False)["accepting"] is False


def test_few_answers_say_nothing(run):
    model, _ = slow_model(run, 9, times=4)
    assert model.first_piece() is None


def salt(model, talk):
    return model._body(talk, 5, True)["cache_salt"]


def test_two_people_never_share_what_the_model_server_remembers():
    model = SaltedVllm("m", "http://127.0.0.1:1/v1")
    start = Conversation().add("system", "same for all")
    one = start.add("user", "typed: open", Picture(1, "image/png", b"one"))
    two = start.add("user", "typed: open", Picture(1, "image/png", b"two"))
    assert salt(model, one) == salt(model, one.add("assistant", "done").add("user", "more"))
    assert salt(model, one) != salt(model, two)
    assert salt(model, one) != salt(SaltedVllm("m", "http://127.0.0.1:1/v1"), one)
    assert salt(model, start.add("user", "ab", "c")) != salt(model, start.add("user", "a", "bc"))
    assert model._body(one, 5, True)["stream"] is True


FILES = sorted((Path(__file__).parents[1] / "models").glob("*.json"))


@pytest.mark.parametrize("file", FILES, ids=lambda f: f.stem)
def test_every_way_to_ask_a_model_keeps_people_apart(file, run):
    """The live server has a function that makes a model from its file, but that one knows no strangers."""
    asked = []

    def answer(request):
        asked.append(json.loads(request.content))
        event = json.dumps({"choices": [{"delta": {"content": "done"}, "finish_reason": "stop"}]})
        return httpx.Response(200, text=f"data: {event}\n\ndata: [DONE]\n\n")

    profile = read_profile(file)
    model = SharedModel(salted(profile, "m", "http://x/v1", transport=httpx.MockTransport(answer)))
    talk = Conversation().add("user", "secret")

    async def scene():
        await read(model, talk)
        first, *_ = [p async for p in model.stream_matching(talk, max_tokens=9, pattern="yes|no")]
        assert first == "done"
        await model.warm(talk)

    run(scene())
    assert len(asked) == 3
    assert len({body["cache_salt"] for body in asked}) == 1
    assert asked[1]["structured_outputs"] == {"regex": "yes|no"}
    for body in asked:
        assert body.items() >= dict(profile.request).items()


@pytest.mark.parametrize("file", FILES, ids=lambda f: f.stem)
def test_a_model_is_made_as_the_live_server_makes_it(file):
    profile = read_profile(file)
    theirs, ours = model_from(profile, "m", "http://x/v1"), salted(profile, "m", "http://x/v1")
    assert isinstance(theirs, (VllmModel, InPixels))
    assert type(ours) is (SaltedVllm if type(theirs) is VllmModel else type(theirs))


def test_a_model_without_patterns_is_asked_without_one(run):
    async def scene():
        model = SharedModel(ScriptedModel(["yes goal"]))
        return [p async for p in model.stream_matching(Conversation(), max_tokens=9, pattern="x")]

    assert "yes goal" in "".join(p for p in run(scene()) if isinstance(p, str))


def test_a_stop_breaks_off_a_check_too(run):
    async def scene():
        model = SharedModel(ScriptedModel(["never"], first=60))
        asking = asyncio.create_task(anext(model.stream_matching(Conversation(), max_tokens=9, pattern="x")))
        await asyncio.sleep(0.05)
        model.stop()
        with pytest.raises(ModelError):
            await asyncio.wait_for(asking, 1)

    run(scene())
