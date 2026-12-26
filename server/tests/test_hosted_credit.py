"""Whether the key and the account at a hosted service have enough for a day. It is said when the server starts."""

import asyncio
import logging

import httpx
import pytest
from hosted_stage import KEY, RULES, URL, hosted, whole

from maximus_server.models import ModelError
from maximus_server.models.hosted import HostedModel, Service
from maximus_server.models.openrouter import account_left, key_left
from maximus_server.spending import Limits, Spending
from maximus_server.testing.service import Inside, MadeUpService
from maximus_server.testing.virtual import run_virtual


def said_at_start(caplog, service, **limits):
    caplog.set_level(logging.INFO)
    run_virtual(hosted(service, **limits).check())
    assert service.asked == []
    return caplog.text


@pytest.mark.parametrize(
    ("left", "account", "who", "amount"),
    [
        (1.5, (100, 0), "the key", "1.50"),
        (5, (5, 3.25), "the account", "1.75"),
        (5, (5, 6), "the account", "0.00"),
        (1.999, (100, 0), "the key", "1.99"),
        (-0.11, (100, 0), "the key", "0.00"),
    ],
)
def test_less_than_a_day_is_said_with_who_has_too_little(caplog, left, account, who, amount):
    service = MadeUpService()
    service.left, service.account = left, account
    said = said_at_start(caplog, service, day=2)
    assert f"{who} at the model service has {amount} USD left" in said
    assert "2.00 USD" in said
    assert said.count("USD left") == 1


def test_both_can_have_too_little(caplog):
    service = MadeUpService()
    service.left, service.account = 1, (5, 4.5)
    said = said_at_start(caplog, service, day=2)
    assert "the key at the model service has 1.00" in said
    assert "the account at the model service has 0.50" in said


@pytest.mark.parametrize(("left", "account"), [(2, (100, 0)), (5, (3, 1))])
def test_enough_for_a_day_needs_no_word(caplog, left, account):
    service = MadeUpService()
    service.left, service.account = left, account
    assert "USD left" not in said_at_start(caplog, service, day=2)


def test_an_account_that_this_key_may_not_see_is_named_as_unknown(caplog):
    service = MadeUpService()
    service.account = None
    said = said_at_start(caplog, service, day=2)
    assert "does not tell this key what the account has left" in said
    assert "USD left" not in said


def test_only_what_may_still_be_spent_in_all_has_to_be_there(caplog, tmp_path):
    """Tries on one's own computer have a limit in all, which can be below that of a day."""
    service = MadeUpService()
    service.account = (5, 4)
    spending = Spending(Limits(5, 2, in_all=4.8), tmp_path / "spent.json")
    model = HostedModel(Service(URL, KEY, RULES, transport=Inside(service)), spending)
    run_virtual(model.check())
    assert "less than the 4.80 USD" in caplog.text
    caplog.clear()
    spending.at_least(4)
    run_virtual(model.check())
    assert "USD left" not in caplog.text


def test_a_service_that_says_nothing_about_the_account_does_not_hold_up_the_start(caplog):
    caplog.set_level(logging.INFO)

    class Slow(Inside):
        async def handle_async_request(self, request):
            """See :class:`httpx.AsyncBaseTransport`."""
            if request.url.path.endswith("/credits"):
                await asyncio.sleep(1000)
            return await super().handle_async_request(request)

    async def main():
        spending = Spending(Limits(2, 1))
        model = HostedModel(Service(URL, KEY, RULES, transport=Slow(MadeUpService())), spending)
        await model.check()
        return asyncio.get_running_loop().time()

    assert run_virtual(main()) <= 5.1
    assert "does not tell" in caplog.text


def test_a_server_without_enough_starts_and_the_person_is_told_when_nothing_is_left():
    """What is there may be enough for today. When it is not, the service itself says so."""

    class Empty(Inside):
        async def handle_async_request(self, request):
            """See :class:`httpx.AsyncBaseTransport`."""
            if request.method == "POST":
                return httpx.Response(402, json={"error": {"code": 402}})
            return await super().handle_async_request(request)

    service = MadeUpService()
    service.account = (5, 6)

    async def main():
        model = HostedModel(Service(URL, KEY, RULES, transport=Empty(service)), Spending(Limits(2, 1)))
        await model.check()
        with pytest.raises(ModelError) as failed:
            await whole(model)
        await asyncio.sleep(0)
        return failed.value, model.spending.today

    refused, spent = run_virtual(main())
    assert "no credit left" in refused.tell
    assert not refused.again
    assert spent == 0


@pytest.mark.parametrize("left", [-0.11, -5, 0])
def test_a_key_that_is_overdrawn_has_nothing_left(left):
    assert key_left({"limit_remaining": left}) == 0


@pytest.mark.parametrize(
    "about", [{}, *({"limit_remaining": odd} for odd in (None, "x", True, float("-inf"), float("nan")))]
)
def test_a_key_that_nothing_is_said_about_is_unknown(about):
    assert key_left(about) is None


@pytest.mark.parametrize(
    ("content", "left"),
    [
        ({"data": {"total_credits": 5, "total_usage": 1.5}}, 3.5),
        ({"data": {"total_credits": 5, "total_usage": 6}}, 0),
        ({"data": {"total_credits": 5}}, None),
        ({"data": None}, None),
        ([], None),
        (None, None),
    ],
)
def test_what_an_account_has_left(content, left):
    assert account_left(content) == left
