"""The live view: the screen also comes while nobody asks for anything. It starts nothing."""

import asyncio
from itertools import pairwise

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.feed import SEEN_AT_MOST_S

BAR = 'click 500 300 button "Bar"\n'


async def looks(s, view, seconds=0.0):
    s.session.view(m.View(s.session.epoch, view))
    await asyncio.sleep(seconds)


async def feed(s, seconds, gap=0.25):
    """The app sends pictures for a while."""
    for _ in range(round(seconds / gap)):
        s.show()
        await asyncio.sleep(gap)


def seen(s):
    return [(round(at, 2), d["frame"]) for at, topic, d in s.events if topic == m.SEEN]


def others(s):
    return [(topic, d) for _, topic, d in s.events if topic != m.SEEN]


# ---- Pictures alone ------------------------------------------------------------------------------


def test_pictures_alone_start_nothing():
    async def scene(s):
        await looks(s, "live")
        await feed(s, 300)

    s = play(scene, then=BAR + "done", seconds=30)
    assert others(s) == []
    assert s.model.asked == s.check_model.asked == []
    assert s.session.task is None


def test_pictures_after_a_finished_request_start_nothing():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await feed(s, 5)
        s.before = (len(others(s)), len(s.model.asked), len(s.check_model.asked))
        await feed(s, 120)

    s = play(scene, then=BAR + "done", seconds=0)
    assert s.states[-1][0] == "done"
    assert (len(others(s)), len(s.model.asked), len(s.check_model.asked)) == s.before


# ---- What the server confirms --------------------------------------------------------------------


def test_the_first_picture_is_confirmed_at_once_and_then_every_few_seconds():
    async def scene(s):
        await looks(s, "live", 1.0)
        await feed(s, 30)

    s = play(scene, seconds=0)
    found = seen(s)
    assert found[0] == (0.0, 1)
    assert all(later[0] - sooner[0] <= SEEN_AT_MOST_S for sooner, later in pairwise(found))
    assert found[-1][1] >= s.shown - SEEN_AT_MOST_S * 4
    assert len(found) < 15  # it is a sign of life, and no answer to each picture
    assert {d["epoch"] for _, t, d in s.events if t == m.SEEN} == {1}


def test_a_screen_that_stands_still_is_confirmed_too():
    async def scene(s):
        await looks(s, "live")

    found = seen(play(scene, seconds=60))
    assert {number for _, number in found} == {1}
    assert len(found) >= 60 / SEEN_AT_MOST_S


def test_a_picture_that_comes_after_the_view_is_confirmed_at_once():
    async def scene(s):
        s.shows_again = False
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        await looks(s, "live", 3.3)
        s.show()

    assert seen(play(scene, seconds=1)) == [(3.3, 2)]


def test_pictures_are_confirmed_during_a_request_too():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await feed(s, 20)

    s = play(scene, [BAR], obey=False, seconds=0)
    assert s.session.task is not None
    assert len(seen(s)) >= 20 / SEEN_AT_MOST_S


def test_a_stop_is_followed_by_a_confirmation_with_the_new_epoch():
    async def scene(s):
        await looks(s, "live", 1)
        s.session.control(m.Control(2, "stop"))

    s = play(scene, seconds=0.1)
    assert [(d["epoch"], d["frame"]) for _, t, d in s.events if t == m.SEEN] == [(1, 1), (2, 1)]


@pytest.mark.parametrize("view", [None, "request", "off"])
def test_nothing_is_confirmed_without_the_live_view(view):
    async def scene(s):
        if view is not None:
            await looks(s, view)
        await feed(s, 20)

    assert seen(play(scene, seconds=1)) == []


@pytest.mark.parametrize("then", ["request", "off"])
def test_confirming_ends_with_the_live_view(then):
    async def scene(s):
        await looks(s, "live", 10)
        await looks(s, then)
        s.at = len(seen(s))

    s = play(scene, seconds=30)
    assert len(seen(s)) == s.at


def test_a_lost_connection_ends_the_live_view_until_the_device_chooses_it_again():
    async def scene(s):
        await looks(s, "live", 1)
        s.shows_again = False
        s.session.disconnected()
        s.at = len(seen(s))
        await asyncio.sleep(20)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()
        await asyncio.sleep(10)
        assert len(seen(s)) == s.at
        await looks(s, "live")

    s = play(scene, seconds=0.5)
    assert seen(s)[s.at :] == [(31.0, 2)]


# ---- A request during the live view --------------------------------------------------------------


@pytest.mark.parametrize("earlier", [False, True])
def test_a_request_starts_with_the_picture_that_is_there(earlier):
    """The screen did not change since, so no new picture comes. It is still what the person sees."""

    async def scene(s):
        await looks(s, "live", 1)
        if earlier:
            await s.say("make it red", utterance="u0")
            await asyncio.sleep(20)
        s.from_ = asyncio.get_running_loop().time()
        await s.say("make it a bar chart", gap=0)

    s = play(scene, then=lambda t: BAR + "done" if "bar" in t.messages[-1].text else "done", seconds=10)
    at = next(at for at, topic, _ in s.events if topic == m.ACTION)
    assert at - s.from_ < 0.3


def test_without_the_live_view_a_picture_from_before_is_waited_for_as_always():
    async def scene(s):
        await s.say("make it red", utterance="u0")
        await asyncio.sleep(20)
        s.from_ = asyncio.get_running_loop().time()
        await s.say("make it a bar chart", gap=0)

    s = play(scene, then=lambda t: BAR + "done" if "bar" in t.messages[-1].text else "done", seconds=10)
    at = next(at for at, topic, _ in s.events if topic == m.ACTION)
    assert at - s.from_ >= 1.0


def test_a_picture_from_an_old_request_is_not_taken_for_the_live_view():
    async def scene(s):
        await looks(s, "request")
        await s.say("make it red", utterance="u0")
        await asyncio.sleep(20)
        await looks(s, "live")
        s.from_ = asyncio.get_running_loop().time()
        await s.say("make it a bar chart", gap=0)

    s = play(scene, then=lambda t: BAR + "done" if "bar" in t.messages[-1].text else "done", seconds=10)
    at = next(at for at, topic, _ in s.events if topic == m.ACTION)
    assert at - s.from_ >= 1.0


def test_stop_ends_the_work_and_not_the_live_view():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart", gap=0.02)
        s.session.control(m.Control(2, "stop"))
        s.at = len(seen(s))
        await feed(s, 12)

    s = play(scene, then=BAR + "done", first=0.5, seconds=0)
    assert s.actions == []
    assert len(seen(s)) - s.at >= 2


# ---- The message ---------------------------------------------------------------------------------


def test_the_view_is_read_and_checked():
    assert m.parse_view({"v": 1, "epoch": 3, "view": "live"}) == m.View(3, "live")
    for bad in ("all", None, 1, ""):
        with pytest.raises(m.BadMessage):
            m.parse_view({"v": 1, "epoch": 3, "view": bad})


def test_a_confirmation_follows_the_contract():
    assert m.seen_message(3, 482) == {"v": 1, "epoch": 3, "frame": 482}


def test_a_newer_epoch_in_the_view_counts_as_a_stop():
    async def scene(s):
        await s.say("make it a bar chart", gap=0.02)
        s.session.view(m.View(5, "live"))

    s = play(scene, then=BAR + "done", first=0.5)
    assert (s.actions, s.session.epoch, isinstance(s, Stage)) == ([], 5, True)
