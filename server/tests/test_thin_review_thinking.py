"""How much the model thinks for each kind of question, and that reviews count for every limit."""

import asyncio
from pathlib import Path

import pytest
from hosted_stage import TALK, hosted, whole
from thin_review_stage import look, step, types

from maximus_server.models import End, ModelError
from maximus_server.models.making import hosted_from
from maximus_server.models.openrouter import THINK_TOKENS, Rules
from maximus_server.models.profile import read_profile
from maximus_server.models.scripted import ScriptedModel
from maximus_server.settings import BadSettings, Settings
from maximus_server.testing.service import KEY, MODEL, PROVIDER, Inside, MadeUpService, Says
from maximus_server.testing.virtual import run_virtual
from maximus_server.thin.review import ANSWER_TOKENS, reviewer_from
from maximus_server.thin.reviewing import Judged

ENV = {"MAXIMUS_MODEL": "x", "MAXIMUS_MODEL_URL": "http://127.0.0.1:1/v1"}
NAME = "MAXIMUS_REVIEW_THINKING"
FAST = Rules(MODEL, (PROVIDER,), "none")
GOOD = 'shown "40 is in B2"\nfinished'
LOOK = look(step(types("40")))
DEEPSEEK = Path(__file__).parents[1] / "deploy" / "models" / "deepseek-v4.1-flash-1214.json"


def settings(**more):
    return Settings.from_env({**ENV, **more})


def test_reviews_think_a_little_unless_it_is_set():
    assert settings().review_thinking == "low"
    assert settings(**{NAME: " High "}).review_thinking == "high"
    with pytest.raises(BadSettings, match=NAME):
        settings(**{NAME: "a bit"})


@pytest.mark.parametrize(("level", "room"), [("low", THINK_TOKENS), ("high", THINK_TOKENS), ("none", 0)])
def test_only_reviews_ask_with_their_level(level, room):
    service = MadeUpService(["done", Says(GOOD, thinks="hm"), "done"])

    async def main():
        model = hosted(service, rules=FAST)
        await whole(model)
        found = await reviewer_from(settings(**{NAME: level}), model).review(LOOK)
        await whole(model.for_checks())
        return found

    assert run_virtual(main()).judged is Judged.FINISHED
    assert [body["reasoning"] for body in service.asked] == [
        {"effort": "none"}, {"effort": level}, {"effort": "none"},
    ]  # fmt: skip
    assert [body["max_tokens"] for body in service.asked] == [100, ANSWER_TOKENS + room, 100]
    assert not service.unfit


def test_deepseek_acts_without_thinking_and_reviews_with_it():
    """With the real file of the model, which gives places in pixels. A review has none."""
    profile = read_profile(DEEPSEEK)
    service = MadeUpService(["done", GOOD], model=profile.tested_with["model"], provider="deepinfra/fp8")
    env = {
        "MAXIMUS_MODEL_FILE": str(DEEPSEEK), "MAXIMUS_MODEL_SERVICE": "openrouter", "MAXIMUS_MODEL_KEY": KEY,
    }  # fmt: skip
    found = Settings.from_env(env)

    async def main():
        everybody = hosted_from(profile, found.hosted, found.model_url, KEY, transport=Inside(service))
        model = everybody.for_session()
        assert [piece async for piece in model.stream(TALK.without_pictures(), max_tokens=100)][-1] == End(
            True, 100, 40, 10
        )
        return await reviewer_from(found, model).review(LOOK)

    assert run_virtual(main()).judged is Judged.FINISHED
    assert [body["reasoning"]["effort"] for body in service.asked] == ["none", "low"]


def test_a_model_that_cannot_change_how_much_it_thinks_is_asked_as_it_is():
    model = ScriptedModel([GOOD])
    assert run_virtual(reviewer_from(settings(), model).review(LOOK)).judged is Judged.FINISHED
    assert len(model.asked) == 1


def test_a_review_counts_for_the_session_and_the_day():
    service = MadeUpService([Says(GOOD, cost=0.003)])

    async def main():
        model = hosted(service, rules=FAST).for_session()
        await reviewer_from(settings(), model).review(LOOK)
        await asyncio.sleep(0)
        return model

    model = run_virtual(main())
    assert model.account.spent == pytest.approx(0.003)
    assert model.spending.today == pytest.approx(0.003)


@pytest.mark.parametrize("limits", [{"session": 0.001}, {"day": 0.001}])
def test_no_review_is_asked_beyond_a_limit(limits):
    service = MadeUpService([GOOD])

    async def main():
        with pytest.raises(ModelError) as failed:
            await reviewer_from(settings(), hosted(service, rules=FAST, **limits)).review(LOOK)
        return failed.value

    failed = run_virtual(main())
    assert "limit" in str(failed)
    assert failed.tell
    assert service.asked == []


@pytest.mark.parametrize("wait", [0.02, 0.5, 3.0])
def test_a_cancelled_review_leaves_no_question_open(wait):
    """Before the first sign, while it thinks, and while it writes. Its cost is still found out."""
    service = MadeUpService([Says(GOOD, first=0.1, between=2.0, thinks="hm", cost=0.002)])

    async def main():
        model = hosted(service, rules=FAST)
        task = asyncio.create_task(reviewer_from(settings(), model).review(LOOK))
        await asyncio.sleep(wait)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(model.service.times.read_on + 0.1)
        hung_up = service.hung_up
        await asyncio.sleep(30)
        return hung_up, model.account.spent, model.service._tasks

    assert run_virtual(main()) == (1, pytest.approx(0.002), set())


def test_an_answer_that_was_all_thinking_is_asked_for_once_more():
    service = MadeUpService([Says("", thinks="hm" * 50, finish="length"), GOOD])

    async def main():
        return await reviewer_from(settings(), hosted(service, rules=FAST)).review(LOOK)

    assert run_virtual(main()).judged is Judged.FINISHED
    assert len(service.asked) == 2
