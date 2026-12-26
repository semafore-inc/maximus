"""The first picture of a request may overtake the message that the screen is shown again.

The app sends both at once, on different tracks. Without the picture, the server would work blindly and give up.
"""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.conversation import Picture

BAR = 'click 500 300 button "Bar"\n'
FRESH, OLD = b"after the off", b"from before the off"


def look(s, view):
    s.session.view(m.View(s.session.epoch, view))


def given(s):
    """The pictures that the model was given."""
    parts = [part for talk in s.model.asked for part in talk.messages[-1].parts]
    return [part.data for part in parts if isinstance(part, Picture)]


def sees(talk):
    return BAR + "done" if talk.pictures else "done"


async def off_for(s, seconds):
    look(s, "live")
    await asyncio.sleep(1)
    look(s, "off")
    await asyncio.sleep(seconds)


@pytest.mark.parametrize("view", ["request", "live"])
@pytest.mark.parametrize("late", [0.0, 0.05, 0.9])
def test_a_picture_that_overtakes_its_view_counts(view, late):
    async def scene(s):
        await off_for(s, 5)
        s.show(FRESH)
        await asyncio.sleep(late)
        look(s, view)
        s.type("make it a bar chart")

    s = play(scene, then=sees)
    assert given(s)[0] == FRESH
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"


def test_the_next_request_may_come_soon_after_the_off():
    async def scene(s):
        await off_for(s, 0.4)
        s.show(FRESH)
        look(s, "request")
        s.type("make it a bar chart")

    assert given(play(scene, then=sees))[0] == FRESH


@pytest.mark.parametrize("before", ["the off", "the request"])
def test_the_first_request_may_come_at_once(before):
    """The app says "off" when it has connected. No picture can be from before that."""

    async def scene(s):
        s.shows_again = False
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(s.session.epoch, None, ()))
        if before == "the off":
            s.show(FRESH)
        look(s, "off")
        if before == "the request":
            s.show(FRESH)
        look(s, "request")
        s.type("make it a bar chart")

    assert given(play(scene, then=sees))[0] == FRESH


@pytest.mark.parametrize(("numbers", "gap"), [((7, 8), 0.7), ((8, 7), 0.4)])
def test_the_newest_of_several_counts(numbers, gap):
    async def scene(s):
        await off_for(s, 5)
        for number in numbers:
            s.shown = number - 1
            s.show(FRESH if number == 8 else OLD)
            await asyncio.sleep(gap)  # each has its own second
        look(s, "request")
        s.type("make it a bar chart")

    assert given(play(scene, then=sees))[0] == FRESH


def test_a_picture_from_before_the_off_never_counts():
    """It may have been overtaken by the "off", and the screen shows something else by now."""

    async def scene(s):
        await off_for(s, 0.1)
        s.show(OLD)
        await asyncio.sleep(0.1)
        look(s, "request")
        s.type("make it a bar chart")

    s = play(scene, then=sees)
    assert OLD not in given(s)


@pytest.mark.parametrize("then", ["nothing", "off", "clear_memory", "lost"])
def test_it_is_not_kept(then):
    """Nobody shows the screen. So the picture is gone after a second, and at once when anything says so."""

    async def scene(s):
        await off_for(s, 5)
        s.shows_again = False
        s.show(OLD)
        assert s.session.frames.latest is None
        if then == "nothing":
            await asyncio.sleep(1.1)
        elif then == "off":
            look(s, "off")
        elif then == "clear_memory":
            s.session.control(m.Control(s.session.epoch, "clear_memory"))
        else:
            s.session.disconnected()
            s.session.reconnected(s.runtime, m.Hello(s.session.epoch, None, ()))
            look(s, "off")
        assert s.session._ahead is None
        look(s, "request")
        s.type("make it a bar chart")

    assert OLD not in given(play(scene, then=sees))
