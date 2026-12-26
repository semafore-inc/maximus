"""One question to a hosted model: what is sent, what comes back, what it costs, and what goes wrong."""

import asyncio
import json
import logging

import httpx
import pytest
from hosted_stage import RULES, TALK, URL, hosted, whole

from maximus_server.models import End, ModelError, PerSession, TakesPattern
from maximus_server.models.hosted import HostedModel, Service, _Question
from maximus_server.models.openrouter import Size, cost_in
from maximus_server.spending import Limits, Spending
from maximus_server.testing.service import KEY, MODEL, PROVIDER, Inside, MadeUpService, Refuses, Says
from maximus_server.testing.virtual import run_virtual


async def failure(model):
    with pytest.raises(ModelError) as failed:
        await whole(model)
    return failed.value


def test_a_question_goes_to_one_provider_that_keeps_nothing():
    service = MadeUpService([Says("done", thinks="hm")])

    async def main():
        return await whole(hosted(service))

    text, end = run_virtual(main())
    assert (text, end) == ("done", End(True, 100, 40, 10, True))
    [body] = service.asked
    assert body["provider"] == {
        "only": [PROVIDER], "allow_fallbacks": False, "require_parameters": True,
        "data_collection": "deny", "zdr": True,
    }  # fmt: skip
    assert (body["model"], body["reasoning"], body["temperature"]) == (MODEL, {"effort": "minimal"}, 0)
    assert (body["max_tokens"], body["stream"]) == (4100, True)
    assert body.keys() == {
        "model",
        "messages",
        "max_tokens",
        "temperature",
        "stream",
        "reasoning",
        "provider",
    }


def test_only_what_it_did_cost_counts():
    service = MadeUpService([Says("done", cost=0.003)])

    async def main():
        model = hosted(service)
        await whole(model)
        await asyncio.sleep(0)
        return model

    model = run_virtual(main())
    assert model.account.spent == pytest.approx(0.003)
    assert model.spending.today == pytest.approx(0.003)


def test_an_answer_that_nobody_reads_to_its_end_is_still_paid_for():
    """The session stops reading after ``done``, and the service names the cost after that."""
    service = MadeUpService([Says("done\n", cost=0.003)])

    async def main():
        model = hosted(service)
        pieces = model.stream(TALK, max_tokens=100)
        assert await anext(pieces) == "done"
        await pieces.aclose()
        held = model.account.spent
        await asyncio.sleep(1)
        return held, model.account.spent

    held, spent = run_virtual(main())
    assert held > spent == pytest.approx(0.003)
    assert (service.hung_up, "/generation" in service.looked) == (0, False)


def test_a_long_answer_that_nobody_wants_is_cut_off_and_its_cost_asked_for():
    service = MadeUpService([Says("x" * 40_000, cost=0.002)])

    async def main():
        model = hosted(service)
        pieces = model.stream(TALK, max_tokens=100)
        await anext(pieces)
        await pieces.aclose()
        await asyncio.sleep(2)
        cut = service.hung_up
        await asyncio.sleep(60)
        return cut, model.account.spent

    assert run_virtual(main()) == (1, pytest.approx(0.002))
    assert "/generation" in service.looked


def test_a_cost_that_never_becomes_known_counts_in_full():
    service = MadeUpService([Says("done", breaks_after=0, known_later=False)])

    async def main():
        model = hosted(service)
        await failure(model)
        held = model.account.spent
        await asyncio.sleep(300)
        return held, model.account.spent

    held, spent = run_virtual(main())
    assert held == spent > 0


def test_a_question_that_was_never_sent_costs_nothing():
    service = MadeUpService()

    async def main():
        model = hosted(service)
        offer, hold = await model.service.offer(), model.account.set_aside(0.5)
        _Question(model.service, offer, hold, TALK, 9).leave()
        await asyncio.sleep(100)
        return model.account.spent

    assert run_virtual(main()) == 0
    assert service.asked == []


def test_nothing_is_asked_without_room_for_the_most_it_can_cost():
    service = MadeUpService()

    async def main():
        model = hosted(service, day=0.001)
        return await failure(model)

    refused = run_virtual(main())
    assert not refused.again
    assert "today" in refused.tell
    assert service.asked == []


def test_each_session_has_its_own_limit_and_all_share_the_day():
    service = MadeUpService(then=Says("done", cost=0.02))

    async def main():
        model = hosted(service, session=0.04)
        assert isinstance(model, PerSession)
        first, second = model.for_session(), model.for_session()
        await whole(first)
        await asyncio.sleep(0)
        refused = await failure(first)
        await whole(second)
        await asyncio.sleep(0)
        return refused, model.spending.today

    refused, today = run_virtual(main())
    assert "session" in refused.tell
    assert today == pytest.approx(0.04)


@pytest.mark.parametrize(
    ("status", "headers", "again", "about"),
    [
        (401, {}, False, "key"),
        (402, {}, False, "no credit left"),
        (402, {"retry-after": "3"}, False, "no credit left"),
        (403, {}, False, "allow"),
        (404, {}, False, "keep nothing"),
        (429, {}, True, "too much"),
        (429, {"retry-after": "7"}, True, "too much"),
        (429, {"retry-after": "3600"}, False, "in a minute"),
        (400, {}, True, ""),
        (408, {}, True, "not answering"),
        (500, {}, True, "not answering"),
        (502, {}, True, "not answering"),
        (503, {}, True, "too much"),
        (529, {}, True, "too much"),
        (302, {"location": "https://elsewhere.example/"}, True, ""),
    ],
)
def test_what_a_refusal_means(status, headers, again, about):
    service = MadeUpService([Refuses(status, headers, "some_kind")])

    async def main():
        model = hosted(service)
        failed = await failure(model)
        await asyncio.sleep(0)
        return failed, model.account.spent

    failed, spent = run_virtual(main())
    assert failed.again is again
    assert about in failed.tell
    assert bool(failed.tell) is bool(about)
    assert str(status) in str(failed)
    assert "some_kind" in str(failed)
    if wanted := headers.get("retry-after"):
        assert not again or failed.after == float(wanted)
    elif again:
        assert 1 <= failed.after <= 2.5
    assert (spent == 0) is (status in (400, 401, 402, 403, 404, 429, 503, 529))


def test_an_error_within_an_answer_is_one_too():
    service = MadeUpService([Says("click it now", fails_after=1, code=429, cost=0.001)])

    async def main():
        model = hosted(service)
        failed = await failure(model)
        await asyncio.sleep(60)
        return failed, model.account.spent

    failed, spent = run_virtual(main())
    assert failed.again
    assert "429" in str(failed)
    assert spent == pytest.approx(0.001)


@pytest.mark.parametrize(
    ("answer", "after"),
    [(Says("done", first=500), 20), (Says("abcdefgh", between=500), 10)],
)
def test_a_service_that_only_says_that_it_is_still_there_is_too_slow(answer, after):
    service = MadeUpService([answer])

    async def main():
        failed = await failure(hosted(service))
        return failed, asyncio.get_running_loop().time()

    failed, took = run_virtual(main())
    assert failed.again
    assert after <= took < after + 1


def test_a_model_that_thinks_for_long_is_not_too_slow():
    service = MadeUpService([Says("done", first=15, thinks="hm", between=9)])
    assert run_virtual(whole(hosted(service)))[0] == "done"


def test_an_answer_of_somebody_else_ends_everything():
    service = MadeUpService([Says("done", provider="Else")])

    async def main():
        model = hosted(service)
        return await failure(model), await failure(model.for_session())

    first, second = run_virtual(main())
    assert not first.again
    assert "provider" in first.tell
    assert second.tell == first.tell
    assert len(service.asked) == 1


def test_a_cut_answer_is_not_complete():
    service = MadeUpService([Says("click", finish="length")])
    assert not run_virtual(whole(hosted(service)))[1].complete


def test_warming_up_costs_nothing_unless_somebody_chose_it():
    service = MadeUpService()

    async def main():
        await hosted(service).warm(TALK)
        assert (service.asked, service.looked) == ([], [])
        await hosted(service, reads_ahead=True).warm(TALK)

    run_virtual(main())
    [body] = service.asked
    assert body["max_tokens"] == 1


def test_it_is_not_held_to_patterns_that_the_service_may_not_know():
    assert not isinstance(hosted(MadeUpService()), TakesPattern)


def test_the_check_finds_a_wrong_key_and_asks_nothing():
    service = MadeUpService()

    async def main():
        with pytest.raises(ModelError) as refused:
            await hosted(service, key="wrong").check()
        await hosted(service).check()
        return refused.value

    refused = run_virtual(main())
    assert "key" in refused.tell
    assert not refused.again
    assert service.asked == []


@pytest.mark.parametrize(
    ("change", "again"),
    [
        ({"provider": "else/fp4"}, False),
        ({"prices": {"prompt": "0.1"}}, False),
        ({"prices": {"prompt": "x", "completion": "-1"}}, False),
    ],
)
def test_without_a_price_nothing_is_asked(change, again):
    service = MadeUpService(**change)

    async def main():
        return await failure(hosted(service))

    assert run_virtual(main()).again is again
    assert service.asked == []


def test_a_service_that_was_away_is_looked_at_again():
    service = MadeUpService(["done"])
    service.up = False

    async def main():
        model = hosted(service)
        assert (await failure(model)).again
        service.up = True
        return await whole(model)

    assert run_virtual(main())[0] == "done"


def test_the_price_is_asked_for_once_by_all(monkeypatch):
    service = MadeUpService()

    async def main():
        model = hosted(service)
        await asyncio.gather(*(whole(model.for_session()) for _ in range(5)))

    run_virtual(main())
    assert len(service.asked) == 5
    assert service.looked == ["/key", f"/models/{MODEL}/endpoints"]


def test_a_new_copy_of_the_server_knows_what_was_spent_before():
    """A platform starts and ends copies as people come and go, and their disks go with them."""
    service = MadeUpService()
    service.spent_today = 4.999

    async def main():
        model = hosted(service, day=5.0)
        return await failure(model), model.spending.today

    error, spent = run_virtual(main())
    assert not error.again
    assert "today" in error.tell
    assert (service.asked, spent) == ([], 4.999)


NO_LIMITS = pytest.mark.parametrize(("limit", "reset"), [(None, None), (5, "daily"), (5, "monthly")])


@NO_LIMITS
def test_without_a_count_that_lasts_a_key_needs_a_limit_that_lasts(limit, reset):
    """A container forgets what it has spent. Nobody can read its log, so the person is told."""
    service = MadeUpService(then="done")
    service.limit, service.limit_reset = limit, reset

    async def main():
        model = hosted(service)
        await model.check()  # the server starts, or else nobody could be told
        refused = await failure(model)
        asked = len(service.asked)
        service.limit, service.limit_reset = 5, None
        return refused, asked, await whole(model)  # without a new start

    refused, asked, (text, _) = run_virtual(main())
    assert not refused.again
    assert "credit limit that never resets" in refused.tell
    assert (asked, text) == (0, "done")


@NO_LIMITS
def test_whoever_runs_the_server_can_do_without_the_limit_of_the_key(limit, reset, caplog):
    """The limit for a day still holds after a new start, because the service says what the key has spent."""
    service = MadeUpService(then="done")
    service.limit, service.limit_reset = limit, reset

    async def main():
        model = hosted(service, day=5.0, needs_limit=False)
        await model.check()
        text, _ = await whole(model)
        asked = len(service.asked)
        service.spent_today = 5.0
        started_again = hosted(service, day=5.0, needs_limit=False)
        return text, asked, await failure(started_again), len(service.asked)

    text, asked, refused, after = run_virtual(main())
    assert (text, asked, after) == ("done", 1, 1)
    assert "limit for today is used up" in refused.tell
    assert "never resets" in caplog.text


def test_a_limit_that_is_taken_away_later_is_noticed():
    service = MadeUpService(then="done")

    async def main():
        model = hosted(service)
        await whole(model)
        service.limit = None
        await asyncio.sleep(3)
        model.service._looked = -1e9  # an hour later
        await whole(model)
        await asyncio.sleep(1)
        return await failure(model)

    assert "credit limit" in run_virtual(main()).tell


@NO_LIMITS
def test_with_a_count_that_lasts_the_operator_is_told(limit, reset, caplog):
    service = MadeUpService()
    service.limit, service.limit_reset = limit, reset
    model = HostedModel(Service(URL, KEY, RULES, transport=Inside(service)), Spending(Limits(1, 1)))

    async def main():
        await model.check()
        return await whole(model)

    assert run_virtual(main())[0] == "wait"
    assert "limit" in caplog.text
    assert "never resets" in caplog.text
    assert "daily" not in caplog.text


def test_a_service_that_does_not_say_what_was_spent_is_not_asked():
    service = MadeUpService(then="done")
    service.says_spent = False

    async def main():
        model = hosted(service)
        refused = await failure(model)
        service.says_spent = True
        return refused, await whole(model)

    refused, (text, _) = run_virtual(main())
    assert refused.again
    assert "cannot count" in refused.tell
    assert text == "done"
    assert len(service.asked) == 1


def test_no_word_no_picture_and_no_key_gets_into_the_log(caplog):
    caplog.set_level(logging.DEBUG)
    service = MadeUpService([Says("secret answer", cost=0.002), Refuses(500), Says("secret", fails_after=0)])

    async def main():
        model = hosted(service)
        await whole(model)
        said = [str(await failure(model)), str(await failure(model)), repr(model.service), repr(model)]
        await asyncio.sleep(100)
        return said

    text = " ".join([caplog.text, *run_virtual(main())])
    assert "first token" in caplog.text
    assert "0.002" in caplog.text
    for private in ("secret", "words", KEY):
        assert private not in text


def test_a_broken_line_is_an_error_that_repeats_nothing():
    def handler(request):
        if request.url.path.endswith("/endpoints"):
            one = {"tag": PROVIDER, "pricing": {"prompt": "0", "completion": "0"}}
            return httpx.Response(200, json={"data": {"endpoints": [one]}})
        return httpx.Response(200, content=b"data: {secret\n\n")

    async def main():
        service = Service(URL, KEY, RULES, transport=httpx.MockTransport(handler))
        return await failure(HostedModel(service, Spending(Limits(1, 1))))

    assert "secret" not in str(run_virtual(main()))


def test_the_same_over_a_real_connection():
    async def main():
        service = MadeUpService([Says("done", cost=0.002), Says("x" * 4000)])
        async with service.running() as url:
            model = HostedModel(Service(url, KEY, RULES), Spending(Limits(1, 1)))
            await model.check()
            text, end = await whole(model)
            pieces = model.stream(TALK, max_tokens=9)
            await anext(pieces)
            await pieces.aclose()
            await model.close()
        return text, end, json.dumps(service.asked[0]["messages"])

    text, end, sent = asyncio.run(main())
    assert (text, end.complete) == ("done", True)
    assert "secret words" in sent


def test_text_in_place_of_a_number_never_gets_into_the_log(caplog):
    caplog.set_level("INFO")
    odd = {"prompt_tokens": "SECRET\nERROR forged", "completion_tokens": -1, "cost": 0.001}

    class Odd(MadeUpService):
        async def _write(self, answer, name, named):
            yield b'data: {"choices":[{"delta":{"content":"done"},"finish_reason":"stop"}]}\n\n'
            yield f"data: {json.dumps({'choices': [], 'usage': odd})}\n\n".encode()

    text, end = run_virtual(whole(hosted(Odd())))
    assert text == "done"
    assert (end.prompt_tokens, end.output_tokens) == (None, None)
    assert "SECRET" not in caplog.text


@pytest.mark.parametrize("cost", [1e308, 10**400, 1001])
def test_a_cost_that_makes_no_sense_counts_as_unknown(cost):
    assert cost_in({"cost": cost}) is None


def test_a_line_without_an_end_does_not_fill_the_memory():
    class Endless(MadeUpService):
        async def _write(self, answer, name, named):
            while True:
                yield b"x" * 1_000_000

    assert "too much" in str(run_virtual(failure(hosted(Endless()))))


def test_a_model_that_only_thinks_is_given_up_before_the_session_does():
    class Thinks(MadeUpService):
        async def _write(self, answer, name, named):
            while True:
                yield b'data: {"choices":[{"delta":{"reasoning":"hm"}}]}\n\n'
                await asyncio.sleep(5)

    async def main():
        failed = await failure(hosted(Thinks()))
        return failed, asyncio.get_running_loop().time()

    failed, took = run_virtual(main())
    assert "too slow" in str(failed)
    assert 34 < took < 40


async def settled(service, talk=TALK, **limits):
    """What one question costs in the books, once everything about it is known, and what was set aside."""
    model = hosted(service, **limits)
    pieces = model.stream(talk, max_tokens=100)
    await anext(pieces)
    held = model.account.spent
    async for _ in pieces:
        pass
    await asyncio.sleep(300)
    return held, model.account.spent


@pytest.mark.parametrize("cost", [0.0, 1e-9])
def test_a_cost_far_below_the_price_is_not_believed(cost):
    """Else no limit would ever be reached. What it says it has read and written counts at its price."""
    held, spent = run_virtual(settled(MadeUpService([Says("done", cost=cost, read=6000)])))
    assert spent == pytest.approx(6000 * 1e-6 + 10 * 4e-6)
    assert spent < held


def test_a_model_that_is_free_costs_nothing():
    service = MadeUpService([Says("done", cost=0.0)], prices={"prompt": "0", "completion": "0"})
    assert run_virtual(settled(service)) == (0, 0)


def test_a_cost_that_is_named_before_the_end_is_not_the_whole_one():
    """The session leaves early, and the service is asked later."""
    service = MadeUpService([Says("x" * 40_000, early=0.0001, cost=0.004)])

    async def main():
        model = hosted(service)
        pieces = model.stream(TALK, max_tokens=100)
        await anext(pieces)
        await pieces.aclose()
        await asyncio.sleep(100)
        return model.account.spent

    assert run_virtual(main()) == pytest.approx(0.004)
    assert "/generation" in service.looked


def test_and_if_nobody_can_say_it_later_the_most_counts():
    service = MadeUpService([Says("click it now", early=0.0001, breaks_after=2, known_later=False)])

    async def main():
        model = hosted(service)
        await failure(model)
        held = model.account.spent
        await asyncio.sleep(300)
        return held, model.account.spent

    held, spent = run_virtual(main())
    assert spent == held > 0.001


@pytest.mark.parametrize("counts", [True, False], ids=["after the usage", "before the usage"])
def test_a_whole_answer_is_kept_if_the_connection_breaks_at_its_end(counts):
    service = MadeUpService([Says("click 1 2", cost=0.002, breaks_at_end=True, counts=counts)])

    async def main():
        model = hosted(service)
        answer = await whole(model)
        await asyncio.sleep(100)
        return answer, model.account.spent

    (text, end), spent = run_virtual(main())
    assert text == "click 1 2"
    assert end.complete
    assert spent == pytest.approx(0.002)


def test_a_question_that_took_more_than_expected_is_booked_and_the_next_one_expects_more():
    """How many tokens a model counts for a picture is only assumed. Nobody is locked out because of that."""
    service = MadeUpService(then=Says("done", read=50_000, cost=0.06))

    async def main():
        model = hosted(service)
        before = (await model.service.offer()).most(Size.of(TALK), 0, model.service.reads)
        first = await whole(model)
        await asyncio.sleep(0)
        spent = model.account.spent
        after = (await model.service.offer()).most(Size.of(TALK), 0, model.service.reads)
        return first[0], spent, before, after, (await whole(model.for_session()))[0]

    first, spent, before, after, second = run_virtual(main())
    assert (first, second) == ("done", "done")
    assert spent == pytest.approx(0.06)
    assert before < 0.01
    assert 0.05 < after < 0.07


def test_a_true_cost_that_breaks_a_limit_ends_only_what_that_limit_is_for():
    service = MadeUpService([Says("done", cost=0.5)], then="done")

    async def main():
        model = hosted(service, session=0.3)
        first = model.for_session()
        await whole(first)
        await asyncio.sleep(0)
        return await failure(first), await whole(model.for_session())

    refused, (text, _) = run_virtual(main())
    assert "this session" in refused.tell
    assert text == "done"


def test_a_number_that_makes_no_sense_does_not_lock_anybody_out():
    service = MadeUpService([Says("done", read=900_000_000)], then="done")

    async def main():
        model = hosted(service)
        await whole(model)
        await asyncio.sleep(0)
        return await whole(model)

    assert run_virtual(main())[0] == "done"


FAILURES = [Refuses(408), Refuses(500), Refuses(502), Says("", cost=0.0), Says("x", fails_after=0, cost=0.0)]  # fmt: skip


@pytest.mark.parametrize("failed", FAILURES, ids=["408", "500", "502", "empty", "error"])
def test_a_long_outage_uses_up_no_limit(failed):
    service = MadeUpService([failed] * 100, then="done")

    async def main():
        model = hosted(service, day=0.2, session=0.1)
        for _ in range(100):
            await failure(model)
        return model.account.spent, model.spending.today, await whole(model)

    spent, today, (text, _) = run_virtual(main())
    assert spent <= 0.0101
    assert today <= 0.0101
    assert text == "done"


def test_an_error_that_did_cost_something_counts_once_that_is_known():
    service = MadeUpService([Refuses(502, cost=0.02)])

    async def main():
        model = hosted(service)
        await failure(model)
        await asyncio.sleep(0)
        at_once = model.account.spent
        await asyncio.sleep(60)
        return at_once, model.account.spent

    at_once, later = run_virtual(main())
    assert at_once < 0.001
    assert later == pytest.approx(0.02)


def test_costs_that_are_not_known_yet_are_no_limit_that_is_used_up():
    """Answers that broke off count in full, until the service can say again what they did cost."""
    service = MadeUpService([Says("click it now", breaks_after=2, cost=0.0001)] * 3, then="done")
    service.counting = False

    async def main():
        model = hosted(service, day=0.08, session=0.06)
        for _ in range(2):
            assert (await failure(model)).again
            await asyncio.sleep(0)
        refused = await failure(model)
        await asyncio.sleep(3600)  # a long outage
        service.counting = True
        await asyncio.sleep(3600)
        return refused, model.account.spent, len(service.asked)

    refused, spent, asked = run_virtual(main())
    assert "not answering" in refused.tell
    assert "limit" not in refused.tell
    assert spent == pytest.approx(0.0002)
    assert asked == 2
