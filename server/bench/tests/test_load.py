# mypy: ignore-errors
import asyncio
import itertools
import re

import pytest

from bench import load
from bench.load import Level, run_level
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End, ModelError
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.testing.virtual import run_virtual


@pytest.fixture(scope="module")
def talk():
    return load.record(seed=1)


def test_a_recorded_talk_only_grows_and_is_long_enough_to_mean_something(talk):
    asked = list(talk.questions())
    assert len(asked) > 20
    for one, two in itertools.pairwise(asked):
        assert two.messages[: len(one.messages)] == one.messages
        assert one.messages[-1].role == "user"
    assert sum(m.role == "system" for m in asked[-1].messages) == 1
    assert asked[-1].pictures >= 10
    assert asked[-1].tokens < 48_000  # the server prepares a shorter one before that


def test_two_sessions_share_nothing_but_the_first_message(talk):
    one, two = (list(talk.marked(mark).questions())[-1] for mark in ("a", "b"))
    assert one.messages[0] == two.messages[0]
    assert not pictures(one) & pictures(two)


def pictures(conversation):
    return {p.data for m in conversation.messages for p in m.parts if isinstance(p, Picture)}


def test_without_reuse_every_question_begins_differently(talk):
    starts = [load.unlike_any_other(q, n).messages[0].text[:20] for n, q in enumerate(talk.questions())]
    assert len(set(starts)) == len(starts)


def test_a_talk_that_begins_again_has_other_pictures():
    level = load.Level(2, seconds=20)
    ready = load.prepare(level, "t")
    shown = [pictures(list(talk.questions())[-1]) for talks in ready for talk in talks]
    assert len(ready) == 2
    assert len(ready[0]) >= 2
    assert sum(map(len, shown)) == len(set.union(*shown))


def test_no_picture_is_ever_new_twice(talk):
    class Sees(Timed):
        def __init__(self):
            super().__init__()
            self.new, self.with_new = [], 0

        async def stream(self, conversation, *, max_tokens):
            if conversation.messages[0].text != CHECK_PROMPT:
                shown = [p.data for p in conversation.messages[-1].parts if isinstance(p, Picture)]
                self.new += shown
                self.with_new += bool(shown)  # one question may bring more than one
            async for piece in super().stream(conversation, max_tokens=max_tokens):
                yield piece

    model = Sees()
    count = 3 * sum(1 for _ in talk.questions())
    found = asyncio.run(
        load.run_level(model, load.Level(1), seconds=20, questions=count, pause=0.0, run="t", talks=[[talk]])
    )
    assert len(model.new) == len(set(model.new)) >= 30
    assert sum(found.with_picture) == model.with_new
    assert not all(found.with_picture)


class Timed:
    """Answers after a while that grows with how many ask at once."""

    name = "timed"

    def __init__(self, broken=False, answer='click 1 2 button "Bar"\nsay "x"\n'):
        self.busy = self.most = self.asked = self.checked = 0
        self.broken, self.answer = broken, answer
        self.starts = set()

    async def stream(self, conversation, *, max_tokens):
        if conversation.messages[0].text == CHECK_PROMPT:
            self.checked += 1
            yield "yes a1\nyes goal\n"
            yield End(True)
            return
        self.asked += 1
        self.starts.add(conversation.messages[0].text)
        if self.broken:
            raise ModelError("the model server answered 500")
        self.busy += 1
        self.most = max(self.most, self.busy)
        try:
            await asyncio.sleep(0.01 * self.busy)
            yield self.answer[:3]
            await asyncio.sleep(0.01)
            yield self.answer[3:]
            yield End(True, 1000, 900, 9)
        finally:
            self.busy -= 1

    async def warm(self, conversation):
        pass


def run(model, sessions=2, **more):
    level = load.Level(sessions, **more)
    return asyncio.run(load.run_level(model, level, seconds=5, questions=12, pause=0.0, run="t"))


def test_a_level_keeps_its_sessions_busy_at_once_and_times_the_first_whole_step():
    model = Timed()
    found = run(model, 4)
    assert model.most == 4
    assert found.questions == len(found.first_step_ms) == 12
    assert min(found.first_step_ms) > 18  # the first text came after 10 ms, but the line was not whole
    assert all(a < b for a, b in zip(found.first_text_ms, found.first_step_ms, strict=True))
    assert found.cached_share == 0.9
    assert found.errors == 0


def test_with_reuse_all_sessions_begin_the_same_and_without_none_do():
    with_it, without = Timed(), Timed()
    run(with_it)
    run(without, reuse=False)
    assert len(with_it.starts) == 1
    assert len(without.starts) == 12


def test_errors_are_counted_and_have_no_time():
    found = run(Timed(broken=True))
    assert found.errors == found.questions == 12
    assert found.first_step_ms == ()


@pytest.mark.parametrize("answer", ["wait\n", 'say "I will"\n', 'title "Chart"\nwait\n'])
def test_an_answer_without_a_step_has_no_time(answer):
    found = run(Timed(answer=answer))
    assert (found.first_step_ms, found.errors, found.without_step) == ((), 0, 12)


def test_a_title_before_the_step_costs_time():
    class Slowly(Timed):
        async def stream(self, conversation, *, max_tokens):
            yield 'title "Chart"\n'
            await asyncio.sleep(0.05)
            yield 'click 1 2 button "Bar"\n'
            yield End(True)

    assert min(run(Slowly(), 1).first_step_ms) > 45


def test_every_question_ends_with_an_order_that_can_be_carried_out(talk):
    asked, plain = list(talk.orders(1)), list(talk.questions())
    assert len(asked) == len(plain)
    for one, two in zip(asked, plain, strict=True):
        *_, newest = (p for m in one.messages for p in m.parts if isinstance(p, Picture))
        order = one.messages[-1].parts[-1]
        assert re.fullmatch(r'typed: "click (.+)"', order)
        assert order[14:-1] in talk.controls[newest.number]
        assert one.messages[:-1] == two.messages[:-1]
        assert one.messages[-1].parts[:-1] == two.messages[-1].parts


def test_a_new_picture_also_starts_a_check():
    model = Timed()
    found = run(model, 1)
    assert model.checked == len(found.check_ms) == sum(found.with_picture) - 1 > 0


def test_a_level_ends_in_time():
    level = load.Level(1)
    talks = load.prepare(level, "t")  # not timed: it takes as long as the computer needs

    async def measure():
        began = asyncio.get_running_loop().time()
        found = await load.run_level(
            Timed(), level, seconds=0.2, questions=10**6, pause=0.0, run="t", talks=talks
        )
        return found, asyncio.get_running_loop().time() - began

    found, took = asyncio.run(measure())
    assert found.questions > 2
    assert took < 2


def test_a_server_that_hangs_does_not_hold_a_level():
    class Hangs(Timed):
        async def stream(self, conversation, *, max_tokens):
            await asyncio.sleep(3600)
            yield ""

    level = load.Level(2)
    found = asyncio.run(
        load.run_level(Hangs(), level, seconds=0.1, questions=9, pause=0.0, run="t", grace=0.1)
    )
    assert found.errors == 2


def test_the_levels_are_the_ones_that_were_asked_for():
    asked = {(level.sessions, level.reuse) for level in load.LEVELS if level.width == 1280}
    assert asked == set(itertools.product((1, 2, 4, 8), (True, False)))
    assert any(level.width > 1280 for level in load.LEVELS)
    names = [level.name for level in load.LEVELS]
    assert len(set(names)) == len(names)
    assert all(re.fullmatch(r"[a-z0-9-]+", name) for name in names)


@pytest.mark.parametrize(("rate", "wait_s", "over"), [(5, 0.05, 0), (10, 0.25, 1.5)])
def test_a_feed_brings_pictures_at_its_own_pace(talk, rate, wait_s, over):
    class Slow:
        name = "slow"
        asked = ()

        async def stream(self, conversation, *, max_tokens):
            self.asked = (*self.asked, conversation)
            await asyncio.sleep(wait_s)
            yield 'click 1 2 button "Bar"\n'
            yield End(True, 10, 0, 1)

    model = Slow()
    level = Level(1, seconds=3, rate=rate)
    result = run_virtual(run_level(model, level, talks=[[talk] * 9]))
    assert level.name == f"1-feed{rate}-1280"
    assert all(pictures(Conversation(q.messages[-1:])) for q in model.asked)
    assert all(result.with_picture)
    assert result.check_ms == ()
    assert abs(result.passed_over - over * result.questions) <= 2
    assert result.questions in ((14, 15) if rate == 5 else (11, 12))
