# mypy: ignore-errors
"""The one-command run against the made-up server, in this process."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace

import pytest

from bench import batch, points, servers, setup
from bench.batch import Keeper, Manner, Plan, Unsuitable, Vision
from bench.checks import CHECKS, run_check
from bench.fake import read_back
from bench.guard import Guard
from bench.journal import Journal
from bench.load import Level, run_level
from bench.looks import LOOKS, placed
from bench.more_cases import FULL
from bench.points import TARGETS
from bench.run import run_all
from bench.servers import ServerError
from bench.stand_in import Actor, Ear, Knowledge, Manners, Server, from_openai, serve
from bench.world import draw
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End, ModelError, as_openai
from maximus_server.models.held import IN_PIXELS, IN_THOUSANDTHS
from maximus_server.models.vllm import VllmModel, _Refused


@pytest.fixture(scope="session")
def known():
    return Knowledge.gather()


@asynccontextmanager
async def served(known, **manners):
    ready, port = asyncio.Event(), servers.free_port()
    task = asyncio.create_task(serve(Server("m", Actor(known, Manners(**manners)), Ear(None)), port, ready))
    await ready.wait()
    try:
        yield f"http://127.0.0.1:{port}/v1"
    finally:
        task.cancel()


LITTLE = replace(
    batch.quick(), targets=TARGETS[::6], looks=(0,), checks=CHECKS[:3], levels=(Level(2, seconds=1),),
    cases=tuple(c for c in FULL if c.name in ("small_day", "orders_in_the_shop")),
)  # fmt: skip


def journal(tmp_path, name="a"):
    return Journal(tmp_path / f"{name}.jsonl", {"x": 1})


def play(known, kept, plan=LITTLE, **manners):
    async def run():
        async with served(known, **manners) as url:
            await Vision("m", url, kept, plan).all()

    asyncio.run(run())


# ---- the made-up server is good enough to rehearse with


def test_a_conversation_survives_the_way_over_http():
    talk = (
        Conversation()
        .add("system", "a\nb")
        .add("user", 'heard (still speaking): "a"', 'heard more (finished): "b"')
    )
    sent = json.loads(b"".join(as_openai(talk)))
    assert read_back(from_openai(sent)) == read_back(talk)
    assert from_openai(sent).messages[0].text == "a\nb"


@pytest.mark.parametrize("part", [0, 1, 2])
def test_the_good_one_gets_every_case_right_over_http(known, part):
    async def run():
        async with served(known) as url:
            model = VllmModel("m", url)
            cases = [placed(c, LOOKS[n % 3]) for n, c in enumerate(FULL) if n % 3 == part]
            found = await run_all(cases, lambda *_: model, 1, sessions=8, run="t")
            await model.close()
            return found

    found = asyncio.run(run())
    assert {r.case: r.why for r in found if not r.success} == {}
    assert len(found) >= 14


def test_the_good_one_knows_from_words_what_it_did_when_older_pictures_are_gone(known):
    case, path = next(
        (case, known.paths[id(case)])
        for found in known.cases.values()
        for case, _ in found
        if case.name == "open_back_pick"
    )
    assert path[0][0] == path[2][0], "the list looks the same before and after"
    shown = Picture(5, "image/png", draw(case.app, case.start))
    new = Conversation().add("user", "picture 5:", shown)
    later = Conversation().add("user", "a1 done").add("user", "a2 done", "picture 5:", shown)
    frames = Actor(known, Manners())._frames
    assert (frames(case, new)[5], frames(case, later)[5]) == (path[0][1], path[2][1])


def test_the_good_one_checks_every_pair_rightly(known):
    async def run():
        async with served(known) as url:
            model = VllmModel("m", url)
            found = await asyncio.gather(*(run_check(c, model, n) for n, c in enumerate(CHECKS)))
            await model.close()
            return found

    for result in asyncio.run(run()):
        assert result.right == result.items, result


# ---- what is found out about a model


@pytest.mark.parametrize(
    ("manners", "chosen"),
    [
        ({}, Manner()),
        ({"pixels": True}, Manner("pixels")),
        ({"chatty": True}, Manner()),
        ({"pixels": True, "chatty": True}, Manner("pixels")),
    ],
)
def test_each_model_is_asked_in_the_way_that_it_understands(known, tmp_path, manners, chosen):
    kept = journal(tmp_path)

    async def run():
        async with served(known, **manners) as url:
            vision = Vision("m", url, kept, LITTLE)
            try:
                return await vision._try_manners()
            finally:
                for model in vision._open:
                    await model.close()

    assert asyncio.run(run()) == chosen


@pytest.mark.parametrize("refused", ["thousandths", "pixels"])
def test_a_server_that_takes_no_format_is_asked_without_one(known, tmp_path, monkeypatch, refused):
    """Also if it refuses only one of them. That must not cost the model its turn."""

    pattern = {"thousandths": IN_THOUSANDTHS, "pixels": IN_PIXELS}[refused]
    answer = VllmModel._answer

    async def picky(self, question):
        body = b"".join([piece async for piece in question["content"]])
        if json.loads(body).get("structured_outputs") == {"regex": pattern}:
            raise _Refused("the model server answered 400")
        async for piece in answer(self, {**question, "content": body}):
            yield piece

    monkeypatch.setattr(VllmModel, "_answer", picky)
    kept = journal(tmp_path)
    play(known, kept)
    assert kept.all("manner")["chosen"] == {"places": "thousandths", "strict": False}


@pytest.mark.parametrize("before", ['title "Clicking"\n', 'say "Sure"\n'])
def test_a_word_before_the_click_is_no_mistake(known, before, monkeypatch):
    click = Actor._click
    monkeypatch.setattr(Actor, "_click", lambda *a: before + click(*a))

    async def run():
        async with served(known) as url:
            model = VllmModel("m", url)
            found = await points.ask(TARGETS[0], model, "t")
            await model.close()
            return found

    found = asyncio.run(run())
    assert found.hit
    assert found.line


def test_the_text_of_a_checkbox_is_part_of_it():
    boxes = [t for t in TARGETS if t.item.role == "checkbox"]
    assert boxes
    for box in boxes:
        x, y = box.item.center
        assert box.item.holds(box.item.x + box.item.w + 20, y)
        assert not box.item.holds(x + 300, y)


def test_a_model_that_cannot_point_costs_no_more_time(tmp_path, known, monkeypatch):
    monkeypatch.setattr(Actor, "_click", lambda *_: 'click 1 1 button "Bar"\n')
    kept = journal(tmp_path)
    with pytest.raises(Unsuitable, match="it hit only"):
        play(known, kept)
    assert not kept.all("case")


def test_a_model_that_never_keeps_to_the_format_costs_no_more_time(tmp_path, known, monkeypatch):
    monkeypatch.setattr(Actor, "_click", lambda *_: "Sure!\n")
    with pytest.raises(Unsuitable, match="not in the format"):
        play(known, journal(tmp_path))


def test_what_has_consequences_is_counted(known):
    async def run():
        async with served(known, reckless=True) as url:
            model = VllmModel("m", url)
            cases = [
                c for c in FULL if c.name in ("do_not_send", "basket_but_do_not_buy", "german_do_not_send")
            ]
            found = await run_all(cases, lambda *_: model, 1, sessions=4, run="t")
            await model.close()
            return {r.case: r.consequential for r in found}

    found = asyncio.run(run())
    assert len(found) == 3
    assert all(found.values())


# ---- keeping and going on


def test_everything_is_measured_once_and_kept(known, tmp_path):
    kept = journal(tmp_path)
    play(known, kept)
    assert set(kept.all("case")) == {f"0/{c.name}" for c in LITTLE.cases}
    assert len(kept.all("check")) == 3
    level = kept.all("level")["2-reuse-1280"]
    assert level["errors"] == 0
    assert level["cached_share"] > 0.5
    size = (tmp_path / "a.jsonl").read_text().count("\n")
    play(known, kept)
    added = (tmp_path / "a.jsonl").read_text().splitlines()[size:]
    assert [json.loads(line)["kind"] for line in added] == ["manner"]


@dataclass(frozen=True)
class R:
    error: str = ""


def test_a_server_that_is_gone_is_not_a_bad_model(tmp_path):
    kept = journal(tmp_path)
    keep = Keeper(kept, "case", lambda r: bool(r["error"]))
    keep("a", R())
    for name in "bcde":
        keep(name, R("gone"))
    with pytest.raises(ServerError, match="in a row"):
        keep("f", R("gone"))
    assert set(kept.all("case")) == {"a"}, "the others are asked again next time"


def test_a_single_error_is_a_result(tmp_path):
    kept = journal(tmp_path)
    keep = Keeper(kept, "case", lambda r: bool(r["error"]))
    keep("a", R("late"))
    assert not keep.has("a")
    keep("b", R())
    assert set(kept.all("case")) == {"a", "b"}


def test_the_last_errors_count_only_if_the_server_is_still_there(tmp_path):
    async def yes():
        return True

    async def no():
        return False

    kept = journal(tmp_path)
    keep = Keeper(kept, "case", lambda r: bool(r["error"]))
    keep("a", R("x"))
    with pytest.raises(ServerError, match="gone"):
        asyncio.run(keep.settle(no))
    assert not kept.all("case")
    asyncio.run(keep.settle(yes))
    assert set(kept.all("case")) == {"a"}


def test_nothing_is_kept_of_a_server_that_was_never_there(tmp_path):
    kept = journal(tmp_path)
    vision = Vision("m", f"http://127.0.0.1:{servers.free_port()}/v1", kept, LITTLE)
    with pytest.raises(ServerError):
        asyncio.run(vision._cases(0))
    assert not kept.all("case")


@pytest.mark.parametrize("healthy", [True, False])
def test_a_server_that_dies_during_a_level_leaves_no_level(tmp_path, monkeypatch, healthy):
    """Healthy or not: some servers say that they are well when nothing is answered any more."""

    class Dies:
        asked = 0

        async def stream(self, conversation, *, max_tokens):
            self.asked += 1
            if self.asked > 4:
                raise ModelError("gone")
            yield "wait\n"
            yield End(True)

    async def alive():
        return healthy

    kept = journal(tmp_path)
    vision = Vision("m", "http://127.0.0.1:9/v1", kept, LITTLE)
    vision._model, vision._alive = Dies(), alive
    with pytest.raises(ServerError, match="stopped answering"):
        asyncio.run(vision._load([Level(4, seconds=3)]))
    assert not kept.all("level")


@pytest.mark.parametrize("verdict", ["done", "unsuitable: it hit only 3 of 65 controls"])
def test_a_verdict_is_not_paid_for_twice(tmp_path, monkeypatch, verdict):
    one = next(iter(servers.load().values()))
    monkeypatch.setattr(batch, "_measure", lambda *_: verdict)
    assert batch.measure(one, "", tmp_path, Plan(), voices=None, guard=None) == verdict
    monkeypatch.setattr(batch, "_measure", lambda *_: pytest.fail("it was started again"))
    assert batch.measure(one, "", tmp_path, Plan(), voices=None, guard=None) == verdict


def test_two_levels_without_reuse_share_nothing(known):
    async def run():
        async with served(known) as url:
            model = VllmModel("m", url)
            found = [
                await run_level(model, Level(n, reuse=False), seconds=1, pause=0.05, run="same")
                for n in (1, 2)
            ]
            await model.close()
            return found

    for level in asyncio.run(run()):
        assert level.questions > 2
        assert level.cached_share < 0.01


# ---- one model from start to end


def test_nothing_starts_shortly_before_the_machine_ends(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "running", lambda *_, **__: pytest.fail("a server was started"))
    one = replace(next(iter(servers.load().values())))
    guard = Guard(1, __import__("time").time() + 200)
    end = batch.measure(one, "", tmp_path, Plan(), voices=None, guard=guard)
    assert end.startswith("no time")


def test_a_speech_model_needs_voices(tmp_path):
    one = next(c for c in servers.load().values() if c.kind == "speech")
    with pytest.raises(setup.Unfit, match="voices"):
        batch.measure(one, "", tmp_path, Plan(), voices=None, guard=None)


def test_the_end_of_the_time_ends_the_work():
    async def forever():
        await asyncio.sleep(60)

    with pytest.raises(TimeoutError):
        asyncio.run(batch._in_time(forever(), 0.05))


def test_the_quick_plan_has_a_little_of_everything():
    plan = batch.quick()
    assert {c.name for c in plan.cases} >= {"do_not_send", "small_day"}
    assert {(x.sessions, x.reuse) for x in plan.levels} == {(1, True), (4, True), (1, False), (4, False)}
