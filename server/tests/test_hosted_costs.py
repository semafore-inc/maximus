"""What counts for a question whose true cost nobody knows yet, and what is kept of an answer that was finished."""

import asyncio
import json

import httpx
import pytest
from hosted_stage import KEY, RULES, TALK, URL, hosted, whole

from maximus_server.models import ModelError
from maximus_server.models.hosted import HostedModel, Service
from maximus_server.models.openrouter import FAILED_USD, Size, limit_lasts
from maximus_server.spending import Limits, Spending
from maximus_server.testing.service import Inside, MadeUpService, Says
from maximus_server.testing.virtual import run_virtual

LATER = 40_000  #: Seconds. By then, nobody asks for a cost any more.


async def most_of(model):
    """What is set aside for one question of these tests."""
    offer = await model.service.offer()
    return offer.most(Size.of(TALK), 100 + RULES.think_tokens, model.service.reads)


async def fails(model):
    with pytest.raises(ModelError) as failed:
        await whole(model)
    await asyncio.sleep(0)
    return failed.value


async def leaves(model):
    """Somebody asks, and does not need it any more before the first word."""
    pieces = model.stream(TALK, max_tokens=100)
    first = asyncio.create_task(anext(pieces))
    await asyncio.sleep(0.1)
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    await pieces.aclose()


class Hangs(Inside):
    """Takes the question, and then says nothing at all, not even a name for it."""

    async def handle_async_request(self, request):
        """See :class:`httpx.AsyncBaseTransport`."""
        if request.method == "POST":
            await asyncio.sleep(1000)
        return await super().handle_async_request(request)


@pytest.mark.parametrize(
    ("answer", "ends"),
    [
        (Says("click it now", fails_after=2, known_later=False), fails),
        (Says("done", breaks_after=0, known_later=False), fails),
        (Says("done", first=60, known_later=False), fails),
        (Says("done", first=60, known_later=False), leaves),
        (Says("done", provider="Else", known_later=False), fails),
    ],
    ids=[
        "error after text",
        "cut before the first word",
        "too slow",
        "left before the first word",
        "somebody else answered",
    ],
)
def test_without_a_cost_the_most_counts_and_not_next_to_nothing(answer, ends):
    async def main():
        model = hosted(MadeUpService([answer]))
        most = await most_of(model)
        await ends(model)
        await asyncio.sleep(5)
        soon = model.spending.today, model.account.spent
        await asyncio.sleep(LATER)
        return most, soon, model.spending.in_all

    most, soon, later = run_virtual(main())
    assert most > 0.01
    assert soon == (pytest.approx(most), pytest.approx(most))
    assert later == pytest.approx(most)


@pytest.mark.parametrize("ends", [fails, leaves])
@pytest.mark.parametrize("cost", [0.0, 0.003])
def test_the_most_counts_only_until_the_service_names_the_cost(ends, cost):
    """It charges nothing for a question that it gave up without an answer, and that is believed."""
    service = MadeUpService([Says("done", first=60, cost=cost)])
    service.counting = False

    async def main():
        model = hosted(service)
        most = await most_of(model)
        await ends(model)
        await asyncio.sleep(5)
        before = model.spending.today
        service.counting = True
        await asyncio.sleep(3600)
        return most, before, model.spending.today

    most, before, after = run_virtual(main())
    assert before == pytest.approx(most)
    assert after == pytest.approx(cost)


class Late(Inside):
    """Healthy, but it takes a while until it gives a question its name."""

    def __init__(self, service, wait):
        super().__init__(service)
        self.wait = wait

    async def handle_async_request(self, request):
        """See :class:`httpx.AsyncBaseTransport`."""
        if request.method == "POST":
            await asyncio.sleep(self.wait)
        return await super().handle_async_request(request)


@pytest.mark.parametrize(("wait", "counts"), [(1.0, True), (4.0, True), (15.0, True), (60.0, False)])
def test_a_question_that_was_left_early_counts_what_it_did_cost(wait, counts):
    """People who interrupt often must not use up their session with what nobody knows. Nobody waits for it."""
    service = MadeUpService(then=Says("done", first=30, cost=0.0002))

    async def main():
        spending = Spending(Limits(5, 5))
        model = HostedModel(Service(URL, KEY, RULES, transport=Late(service, wait)), spending)
        most = await most_of(model)
        began = asyncio.get_running_loop().time()
        await leaves(model)
        took = asyncio.get_running_loop().time() - began
        await asyncio.sleep(3)
        doubtful = model.account.doubtful
        await asyncio.sleep(LATER)
        return took, doubtful, most, model.account.spent

    took, doubtful, most, spent = run_virtual(main())
    assert took < 0.2
    assert doubtful in (0, pytest.approx(most))
    assert spent == pytest.approx(0.0002 if counts else most)
    assert service.hung_up == (1 if counts else 0)


def test_after_its_name_a_question_that_nobody_needs_is_not_read_for_long():
    service = MadeUpService(then=Says("word " * 200, first=0.1, between=1))

    async def main():
        spending = Spending(Limits(5, 5))
        model = HostedModel(Service(URL, KEY, RULES, transport=Late(service, 4)), spending)
        await leaves(model)
        await asyncio.sleep(5)
        early = service.hung_up
        await asyncio.sleep(1)
        return early, service.hung_up

    assert run_virtual(main()) == (0, 1)


def test_a_session_that_waits_for_costs_is_not_called_used_up():
    service = MadeUpService(then=Says("done", first=30))

    async def main():
        spending = Spending(Limits(5, 0.05))
        model = HostedModel(Service(URL, KEY, RULES, transport=Late(service, 10)), spending)
        most = await most_of(model)
        for _ in range(int(0.05 / most)):
            await leaves(model)
        return await fails(model)

    assert "not known yet" in str(run_virtual(main()))


def test_a_question_without_a_name_counts_in_full_for_good():
    """Nobody can ask what it did cost. The session ends there, and the next one can go on."""
    service = MadeUpService()

    async def main():
        spending = Spending(Limits(5, 0.05))
        model = HostedModel(Service(URL, KEY, RULES, transport=Hangs(service)), spending)
        most = await most_of(model)
        for _ in range(int(0.05 / most)):
            assert "too slow" in str(await fails(model))
        return most, spending.today, await fails(model), await fails(model.for_session())

    most, today, refused, other = run_virtual(main())
    assert today == pytest.approx(int(0.05 / most) * most)
    assert "this session" in refused.tell
    assert "too slow" in str(other)
    assert service.asked == []


@pytest.mark.parametrize("wait", [0.2, 5.0], ids=["still reading", "asking for the costs"])
def test_costs_that_are_open_when_the_server_stops_count_in_full(tmp_path, wait):
    """The next start reads them from the file, and nobody asks for them again."""
    file = tmp_path / "spent.json"
    service = MadeUpService(then=Says("done", first=60, cost=0.003))
    service.counting = False

    async def main():
        model = hosted(service, file=file)
        most = await most_of(model)
        await asyncio.gather(*(leaves(model) for _ in range(10)))
        await asyncio.sleep(wait)
        await model.close()
        return most

    most = run_virtual(main())
    assert len(service.asked) == 10
    assert Spending(Limits(5, 5), file).in_all == pytest.approx(10 * most)


ERROR = json.dumps({"choices": [{"delta": {}, "finish_reason": "error"}], "error": {"code": 502}}).encode()
USAGE = json.dumps({"choices": [], "usage": {"cost": 0.002}}).encode()


@pytest.mark.parametrize(
    "tail",
    [b'data: {"choices": [], "usa', b"data: " + ERROR + b"\n\n", b"data: " + USAGE + b"\n\ndata: " + ERROR],
    ids=["half a line", "an error", "an error after the usage"],
)
def test_what_comes_after_a_finished_answer_does_not_take_it_back(tail):
    class Ends(MadeUpService):
        async def _write(self, answer, name, named):
            for delta, reason in (({"content": "click 1 2"}, None), ({}, "stop")):
                said = {"id": name, "choices": [{"delta": delta, "finish_reason": reason}]}
                yield f"data: {json.dumps(said)}\n\n".encode()
            yield tail

    async def main():
        model = hosted(Ends([Says(cost=0.002)]))
        answer = await whole(model)
        await asyncio.sleep(60)
        return answer, model.account.spent

    (text, end), spent = run_virtual(main())
    assert text == "click 1 2"
    assert end.complete
    assert spent == pytest.approx(0.002)


def test_a_finished_answer_of_somebody_else_is_still_refused():
    """Also if two sessions find that at the same time, and the connections take a moment to close."""

    class Changes(MadeUpService):
        async def _write(self, answer, name, named):
            try:
                for by, delta, reason in ((named, {"content": "done"}, "stop"), ("Else", {}, None)):
                    choices = [{"delta": delta, "finish_reason": reason}]
                    said = {"id": name, "provider": by, "choices": choices}
                    yield f"data: {json.dumps(said)}\n\n".encode()
            finally:
                await asyncio.sleep(0.1)

    async def main():
        model = hosted(Changes())
        return await asyncio.gather(fails(model), fails(model.for_session()))

    assert all("provider" in refused.tell for refused in run_virtual(main()))


@pytest.mark.parametrize(("finish", "is_failure"), [("stop", True), ("length", False)])
def test_an_empty_answer_that_was_cut_off_is_no_failure(finish, is_failure):
    """All the room went into something that nobody shows, so the model has worked."""
    service = MadeUpService([Says("", finish=finish, counts=False, known_later=False)])

    async def main():
        model = hosted(service)
        most = await most_of(model)
        assert "empty" in str(await fails(model))
        soon = model.spending.today
        await asyncio.sleep(LATER)
        return most, soon, model.spending.in_all

    most, soon, later = run_virtual(main())
    assert soon == later == pytest.approx(FAILED_USD if is_failure else most)


def test_a_stream_that_just_ends_is_no_failure_that_the_service_names():
    """Only comments came. The model may have worked on it, so the most counts."""

    class Ends(MadeUpService):
        async def _write(self, answer, name, named):
            yield b": OPENROUTER PROCESSING\n\n"

    async def main():
        model = hosted(Ends([Says(known_later=False)]))
        most = await most_of(model)
        assert "empty" in str(await fails(model))
        return most, model.spending.today

    most, today = run_virtual(main())
    assert today == pytest.approx(most)


@pytest.mark.parametrize(
    ("key", "lasts"),
    [
        ({"limit": 5, "limit_reset": None}, True),
        ({"limit": 5}, False),
        ({"limit": 5, "limit_reset": "daily"}, False),
        ({"limit": None, "limit_reset": None}, False),
    ],
)
def test_a_limit_lasts_only_if_the_service_says_so(key, lasts):
    assert limit_lasts(key) is lasts


def test_without_a_word_about_its_reset_a_limit_is_not_enough():
    """In a container, where only that limit holds for good."""

    class Silent(Inside):
        async def handle_async_request(self, request):
            """See :class:`httpx.AsyncBaseTransport`."""
            if request.url.path.endswith("/key"):
                return httpx.Response(200, json={"data": {"limit": 5, "usage_daily": 0}})
            return await super().handle_async_request(request)

    service = MadeUpService(then="done")

    async def main():
        spending = Spending(Limits(5, 5))
        connection = Service(URL, KEY, RULES, transport=Silent(service), counted_by=spending)
        return await fails(HostedModel(connection, spending))

    assert "never resets" in run_virtual(main()).tell
    assert service.asked == []
