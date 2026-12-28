import asyncio
import json
import time

import httpx
import pytest

from maximus_hosting.shared import Places, SaltedVllm, SharedModel
from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End, ModelError, PerSession
from maximus_server.models.scripted import ScriptedModel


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


class Busy:
    name = "busy"

    async def stream(self, _talk, *, max_tokens):
        raise ModelError("busy", tell="Try later.", after=0.3)
        yield "never"


def test_a_service_that_is_busy_is_waited_for_here(run):
    async def scene():
        model = SharedModel(Busy())
        began = time.monotonic()
        with pytest.raises(ModelError) as caught:
            await read(model)
        assert time.monotonic() - began >= 0.3
        assert (caught.value.tell, caught.value.after, caught.value.again) == ("Try later.", 0, True)

    run(scene(), 2)


def test_a_stop_ends_that_wait(run):
    async def scene():
        busy = Busy()
        model = SharedModel(busy)
        reading = asyncio.create_task(read(model))
        await asyncio.sleep(0.05)
        assert model.quiet_for() == 0  # somebody is in the middle of something
        model.stop()
        with pytest.raises(ModelError, match="stopping"):
            await asyncio.wait_for(reading, 0.1)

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


async def ask(model, talk):
    async for _ in model.stream(talk, max_tokens=5):
        pass


async def ask_for_a_pattern(model, talk):
    async for _ in model.stream_matching(talk, max_tokens=5, pattern="yes|no"):
        pass


def salt(model, talk, how=ask):
    """The salt in what the model server really gets."""
    got = []

    def answer(request):
        got.append(json.loads(request.content))
        end = {"choices": [{"delta": {"content": "wait"}, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(end)}\n\ndata: [DONE]\n\n")

    async def main():
        model._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        await how(model, talk)
        await model.close()

    asyncio.run(main())
    assert len(got) == 1
    return got[0]["cache_salt"]


def test_two_people_never_share_what_the_model_server_remembers():
    model = SaltedVllm("m", "http://127.0.0.1:1/v1")
    start = Conversation().add("system", "same for all")
    one = start.add("user", "typed: open", Picture(1, "image/png", b"one"))
    two = start.add("user", "typed: open", Picture(1, "image/png", b"two"))
    assert salt(model, one) == salt(model, one.add("assistant", "done").add("user", "more"))
    assert salt(model, one) != salt(model, two)
    assert salt(model, one) != salt(SaltedVllm("m", "http://127.0.0.1:1/v1"), one)
    assert salt(model, start.add("user", "ab", "c")) != salt(model, start.add("user", "a", "bc"))
    named = [start.add("user", Controls(1, (Control(name, "button", 1, 2),))) for name in ("A", "B")]
    assert salt(model, named[0]) != salt(model, named[1])


def test_a_session_keeps_its_salt_when_its_conversation_begins_anew():
    """Or else the model server would read even the rules anew each time."""
    model = SaltedVllm("m", "http://127.0.0.1:1/v1")
    mine, other = Conversation.begin("rules"), Conversation.begin("rules")
    said = salt(model, mine.add("user", "typed: open", Picture(1, "image/png", b"one")))
    assert said == salt(model, mine.add("user", "So far: opened it", Picture(9, "image/png", b"nine")))
    assert said != salt(model, other.add("user", "typed: open", Picture(1, "image/png", b"one")))
    assert said != salt(SaltedVllm("m", "http://127.0.0.1:1/v1"), mine)
    assert mine.key not in said


@pytest.mark.parametrize("how", [ask, ask_for_a_pattern, SaltedVllm.warm])
def test_every_question_has_the_salt(how):
    model = SaltedVllm("m", "http://127.0.0.1:1/v1")
    talk = Conversation().add("system", "same for all").add("user", "typed: open")
    assert salt(model, talk, how) == salt(model, talk)


class Paid:
    """Keeps something for each session, as a hosted model does."""

    name = "paid"

    def __init__(self, account="all", use="work"):
        self.account, self.use = account, use

    def for_session(self):
        return Paid(object(), self.use)

    def for_checks(self):
        return Paid(self.account, "checks")

    async def stream(self, _talk, *, max_tokens):
        yield self.use

    async def warm(self, _talk):
        pass


def test_each_session_and_its_checks_have_one_account(run):
    shared = SharedModel(Paid())
    assert isinstance(shared, PerSession)
    one, two = shared.for_session(), shared.for_session()
    assert isinstance(one, PerSession)
    assert one._model.account is not two._model.account
    assert one.for_checks()._model.account is one._model.account
    assert run(read(one.for_checks())) == ["checks"]
    assert run(read(one)) == ["work"]


def test_a_model_without_accounts_is_the_same_for_all():
    shared = SharedModel(ScriptedModel(["x"]))
    assert shared.for_session() is shared
    assert shared.for_checks() is shared
