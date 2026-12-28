"""An answer that was asked for while a step still ran can only be "wait".

So once a picture shows the step, the question is taken back, and the model is asked with that picture.
"""

import asyncio

import pytest
from stage import play
from test_live_view import looks

from maximus_server.work import DECIDE

BAR, PIE = 'click 500 300 tab "Bar"', 'click 500 400 tab "Pie"'
CLOCK, CLOSE = (960, 0, 30, 10), (450, 250, 100, 100)


def shown(call):
    """The newest picture. It says how many steps show in it."""
    seen = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
    return int(seen[-1].split()[0]) if seen else 0


def by_sight(call):
    """Clicks one after the other, each only once the picture shows the one before it."""
    wrote = sum("click" in one.text for one in call.messages if one.role == "assistant")
    wrote -= sum("not sent, because more was said" in one.text for one in call.messages)
    if shown(call) < wrote:
        return "wait"
    return [BAR, PIE, "done"][min(wrote, 2)]


def program(*texts, runs=0.4, shows=0.3, first=1.0, gap=0.7, seconds=15, clock=0.0, then=by_sight, **more):
    """Each step takes ``runs`` seconds, and shows ``shows`` seconds after its end. The person speaks meanwhile."""

    async def scene(s):
        s.obey = False
        s.number = 0
        s.show(b"0 0")
        loop = asyncio.get_running_loop()

        def effect():
            s.number += 1
            s.show(b"%d %d" % (s.number, s.shown))

        async def device():
            done = 0
            while True:
                for step in s.actions[done:]:
                    done += 1
                    await asyncio.sleep(runs)
                    s.finish(step["id"], picture=False)
                    loop.call_later(shows, effect)
                await asyncio.sleep(0.01)

        async def ticks():
            while clock:
                await asyncio.sleep(clock)
                s.show(b"%d %d" % (s.number, s.shown))

        work = [asyncio.create_task(device()), asyncio.create_task(ticks())]
        await s.say(*texts, gap=gap)
        await asyncio.sleep(seconds)
        for one in work:
            one.cancel()

    return play(scene, then=then, first=first, seconds=0.1, sees=False, **more)


def at(s, topic):
    return [when for when, found, _ in s.events if found == topic]


# ---- a question that was asked while a step ran


def test_the_next_step_comes_one_answer_after_the_screen_shows_the_last_one():
    s = program("click bar", "click bar and", "click bar and then pie", gap=0.65)
    assert s.labels == ["Bar", "Pie"]
    first, second = at(s, "maximus.action")
    # It ran for 0.4 s and showed 0.3 s later. The question about the last words waited for its result.
    assert second - first == pytest.approx(0.4 + 0.3 + 1.0, abs=0.1)
    assert s.session.counters["outrun"] == 0


def test_nothing_is_taken_back_while_another_step_still_runs():
    """Otherwise, a model that is slower than the steps would never get to answer."""
    both = f"{BAR}\n{PIE}"

    def two(call):
        wrote = any("click" in one.text for one in call.messages if one.role == "assistant")
        return both if not wrote else "done" if shown(call) >= 2 else "wait"

    s = program(
        "click bar", "click bar and pie", "click bar and pie please", gap=1.2, runs=0.5, shows=0.05, then=two
    )
    assert s.labels == ["Bar", "Pie"]
    assert s.session.counters["outrun"] <= 1
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("clock", [0.1, 0.25, 0.4])
def test_a_clock_takes_nothing_back(clock):
    """Every picture is new then. Only the one that shows the step counts, and that comes once for each step."""
    s = program("click bar", "click bar and then pie", clock=clock, runs=0.3, shows=0.9)
    assert s.labels == ["Bar", "Pie"]
    assert s.session.counters["outrun"] <= 2
    assert s.states[-1][0] == "done"


def scene_with_areas(place):
    """The model is asked again while its step runs. Then something moves at the ``place``, and only then the effect."""

    async def scene(s):
        s.obey = False
        s.show(b"0 0", changed=place)  # long before the step
        await s.say("click bar", gap=0.7)
        s.show(b"0 1", changed=CLOCK)
        await asyncio.sleep(0.6)  # so long that nobody waits for its result before asking
        await s.say("and then", utterance="u2", gap=0.1)  # the step still runs when this is asked about
        s.finish(s.actions[0]["id"], picture=False)
        s.show(b"0 2", changed=CLOCK)
        await asyncio.sleep(0.1)
        s.ticked = s.session.counters["outrun"]
        s.show(b"1 2", changed=place)
        await asyncio.sleep(0.01)
        s.showed = s.session.counters["outrun"]

    return scene


@pytest.mark.parametrize("place", [CLOSE, (0, 900, 1000, 100)])
def test_a_clock_is_not_taken_for_the_effect(place):
    """The Mac app says which part has changed. The question goes on until another part does.

    That part may have changed before, such as a menu that is opened once more.
    """
    s = play(scene_with_areas(place), then=by_sight, first=0.6, seconds=6, sees=False)
    assert (s.ticked, s.showed) == (0, 1)


def test_an_answer_that_nobody_would_ask_for_again_is_waited_for():
    """The model has said that it is done, and that is being looked at. Its next answer may say something else."""

    async def scene(s):
        s.check_model._first = 1.5
        await s.say("make it a bar chart", "make it a bar chart", gap=0.3)

    s = play(scene, [f"{BAR}\ndone", PIE], then="wait", first=0.5, seconds=20)
    assert s.labels == ["Bar", "Pie"]
    assert s.session.counters["outrun"] == 0


# ---- a model that waits because nothing shows yet


@pytest.mark.parametrize("shows", [0.9, 1.5, 2.2, 2.8])
def test_a_model_that_waits_for_the_effect_is_asked_once_it_shows(shows):
    s = program("click bar and then pie", shows=shows, first=0.3)
    assert s.labels == ["Bar", "Pie"]
    assert s.states[-1][0] == "done"
    first, second = at(s, "maximus.action")
    assert second - first == pytest.approx(0.4 + shows + 0.3, abs=0.15)


@pytest.mark.parametrize("first", [0.05, 0.3, 0.8, 1.9])
@pytest.mark.parametrize("runs", [0.05, 0.5])
def test_at_no_moment_is_a_question_lost(first, runs):
    """The picture may come before the question, while it is out, with its answer or after that."""
    for shows in range(5, 295, 15):
        s = program("click bar and then pie", shows=shows / 100, first=first, runs=runs, seconds=20)
        assert (s.labels, s.states[-1][0]) == (["Bar", "Pie"], "done"), shows


def test_a_step_that_shows_nothing_costs_no_time():
    """Copying is one. The model is told at once to decide, and no picture is waited for."""

    def stubborn(call):
        wrote = any("click" in one.text for one in call.messages if one.role == "assistant")
        told = any(DECIDE in one.text for one in call.messages[1:])
        return BAR if not wrote else PIE if told else "wait"

    s = program("click bar and then pie", shows=60, first=0.3, then=stubborn, seconds=12)
    first, second = at(s, "maximus.action")[:2]
    assert second - first <= 0.4 + 0.3 + 0.3 + 0.7


def test_new_words_do_not_wait_for_the_picture():
    async def scene(s):
        s.obey = False
        s.show(b"0 0")
        await s.say("click bar", gap=0.6)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(1.2)  # the model has said "wait" by now
        s.asked = len(s.model.asked)
        await s.say("no, pie", utterance="u2", gap=0.7)
        s.then = len(s.model.asked)

    s = play(scene, then=by_sight, first=0.3, seconds=8, sees=False)
    assert s.then > s.asked


def test_new_words_still_count_as_new_if_their_question_was_taken_back():
    """They ask to wait for something more. That holds although the model is asked about them twice."""

    def waits(call):
        said = " ".join(one.text for one in call.messages if one.role == "user")
        wrote = any("click" in one.text for one in call.messages if one.role == "assistant")
        what = "upload" if "upload" in said else "download"
        return f'wait "the {what} is finished"' if wrote else BAR

    async def scene(s):
        s.obey = False
        await looks(s, "live")
        s.show(b"0")
        s.type("click bar and tell me when the download is finished")
        await asyncio.sleep(0.7)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(1.8)
        s.waited = s.of("maximus.task")[-1]["title"]
        s.type("and tell me when the upload is finished")
        await asyncio.sleep(0.2)
        s.show(b"1")  # the step from before shows now

    s = play(scene, then=waits, first=0.5, seconds=5, sees=False)
    assert s.waited == "Waiting: the download is finished"
    assert s.session.counters["outrun"] == 1
    assert s.of("maximus.task")[-1]["title"] == "Waiting: the upload is finished"
