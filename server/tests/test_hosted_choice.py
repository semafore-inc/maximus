"""Which provider is asked. The second choice is for a new question, and never repeats one that has begun."""

import asyncio
import logging

import pytest
from hosted_stage import RULES, TALK, hosted, whole
from test_hosted_sessions import CLICK, HostedStage, run

from maximus_server.models import ModelError
from maximus_server.models.openrouter import Rules, offers_from
from maximus_server.session import LiveSession
from maximus_server.testing.service import MODEL, PROVIDER, MadeUpService, Refuses, Says
from maximus_server.testing.virtual import run_virtual

SECOND = "other/fp8"
TWO = Rules(MODEL, (PROVIDER, SECOND), "minimal", think_tokens=4000)
EMPTY = [Says(""), Says(" \n \n"), Says("", thinks="click 5 5"), Says("", finish="length")]
NAMES = ["nothing", "blanks", "only thoughts", "cut off"]


def two(answers=(), **more):
    return MadeUpService(answers, others=(SECOND,), **more)


async def failure(model):
    with pytest.raises(ModelError) as failed:
        await whole(model)
    return failed.value


@pytest.mark.parametrize(
    "fault",
    [Refuses(429), Refuses(429, {"retry-after": "900"}), Refuses(500), Refuses(404), Refuses(400),
     Says("x", first=60), Says("abc", breaks_after=0), Says("abc", fails_after=0), *EMPTY],
)  # fmt: skip
def test_after_a_fault_the_next_question_goes_to_the_second_choice(fault):
    service = two([fault, "done"])

    async def main():
        model = hosted(service, rules=TWO)
        failed = await failure(model)
        return failed, (await whole(model))[0]

    failed, text = run_virtual(main())
    assert failed.again
    assert failed.after == 0
    assert text == "done"
    assert service.providers == [PROVIDER, SECOND]
    assert service.unfit == []


@pytest.mark.parametrize(("fault", "rests"), [(Refuses(503), 60), (Refuses(404), 3600)])
def test_the_first_choice_is_asked_again_after_a_while(fault, rests):
    service = two([fault], then="done")

    async def main():
        model = hosted(service, rules=TWO)
        await failure(model)
        await asyncio.sleep(rests - 5)
        await whole(model.for_session())
        await asyncio.sleep(10)
        await whole(model)

    run_virtual(main())
    assert service.providers == [PROVIDER, SECOND, PROVIDER]


def test_an_answer_that_had_begun_is_gone_on_with_at_the_same_provider():
    service = two([Says("click it now", breaks_after=1)], then="done")

    async def main():
        model = hosted(service, rules=TWO)
        await failure(model)
        await whole(model)
        await whole(model)

    run_virtual(main())
    assert service.providers == [PROVIDER, PROVIDER, SECOND]


def test_a_check_in_between_changes_nothing_about_that():
    """The step of the broken answer has run and is checked. The check is a new question, the next one is not."""
    s = HostedStage([Says(CLICK + "say and now the rest", breaks_after=len(CLICK) // 4 + 2)], rules=TWO)
    s.service.others = (SECOND,)
    run(s)
    checks = ["You compare two pictures" in str(question["messages"][0]) for question in s.service.asked]
    asked = list(zip(checks, s.service.providers, strict=True))
    assert s.labels == ["Bar"]
    assert [provider for check, provider in asked if not check][:2] == [PROVIDER, PROVIDER]
    assert (True, PROVIDER) not in asked
    assert (True, SECOND) in asked


def test_a_session_checks_with_the_same_purse():
    async def main():
        s = HostedStage()
        checks = LiveSession(s.hosted, s.runtime)._checker._model
        assert checks is not s.hosted
        assert checks.account is s.hosted.account

    run_virtual(main())


@pytest.mark.parametrize("status", [401, 402, 403])
def test_what_is_wrong_with_the_account_does_not_get_better_elsewhere(status):
    service = two([Refuses(status)])
    assert not run_virtual(failure(hosted(service, rules=TWO))).again
    assert service.providers == [PROVIDER]


def test_when_both_have_a_fault_the_one_that_has_rested_longer_is_asked():
    service = two([Refuses(500), Refuses(500)], then="done")

    async def main():
        model = hosted(service, rules=TWO)
        await failure(model)
        await asyncio.sleep(1)
        second = await failure(model)
        await whole(model)
        return second

    assert run_virtual(main()).after > 0
    assert service.providers == [PROVIDER, SECOND, PROVIDER]


def test_a_provider_that_is_not_offered_is_left_out(caplog):
    service = MadeUpService(then="done", provider=SECOND)
    run_virtual(whole(hosted(service, rules=TWO)))
    assert service.providers == [SECOND]
    assert f"never asked: {PROVIDER}" in caplog.text


def test_a_name_without_a_kind_stands_for_all_of_them_at_the_highest_price():
    def one(tag, prompt, completion="2"):
        return {"tag": tag, "provider_name": "P", "pricing": {"prompt": prompt, "completion": completion}}

    listed = [one("maker/fp8", "1", "3"), one("maker/fp4", "2"), one("maker2/fp8", "9")]
    offers = offers_from({"data": {"endpoints": listed}}, Rules(MODEL, ("maker",), "low"))
    assert dict(offers["maker"].prices) == {"prompt": 2.0, "completion": 3.0}
    listed.append({"tag": "maker/free", "pricing": {}})
    with pytest.raises(ModelError):
        offers_from({"data": {"endpoints": listed}}, Rules(MODEL, ("maker",), "low"))


@pytest.mark.parametrize("empty", EMPTY, ids=NAMES)
def test_an_empty_answer_is_a_fault_that_is_paid_for(empty):
    service = MadeUpService([empty])

    async def main():
        model = hosted(service, rules=RULES)
        failed = await failure(model)
        await asyncio.sleep(0)
        return failed, model.account.spent

    failed, spent = run_virtual(main())
    assert failed.again
    assert "empty" in str(failed)
    assert spent == pytest.approx(0.001)


@pytest.mark.parametrize("empty", EMPTY, ids=NAMES)
def test_a_request_does_not_end_as_done_because_nothing_was_written(empty):
    s = run(HostedStage([empty, CLICK]))
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"
    s = HostedStage()
    s.service.then = empty
    run(s)
    assert s.actions == []
    assert s.states[-1][0] == "failed"
    assert s.is_closed


def test_an_empty_answer_while_reading_ahead_is_none():
    service = two([Says("")])

    async def main():
        model = hosted(service, rules=TWO, reads_ahead=True)
        await model.warm(TALK)
        await whole(model)

    run_virtual(main())
    assert service.providers == [PROVIDER, PROVIDER]


def test_the_log_says_who_answered(caplog):
    caplog.set_level(logging.INFO)

    async def main():
        model = hosted(two([Refuses(500)], then="done"), rules=TWO)
        await failure(model)
        await whole(model)

    run_virtual(main())
    assert f"an answer of {SECOND}: first token" in caplog.text


@pytest.mark.parametrize(
    ("finish", "said"),
    [("stop", "reason stop,"), ("length", "reason length,"), ("a\nsecret", "reason other,")],
)
def test_the_log_says_why_an_answer_had_no_text(finish, said, caplog):
    """Not in the words of the service, which could be anything."""
    service = MadeUpService([Says("", finish=finish)])

    async def main():
        await failure(hosted(service, rules=RULES))

    run_virtual(main())
    assert f"an answer without text: finish {said}" in caplog.text
    assert "secret" not in caplog.text
