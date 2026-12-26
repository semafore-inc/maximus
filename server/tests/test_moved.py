"""A banner may push a button down before anybody sees what the click did. It is still the same button."""

import asyncio
import re

import pytest
from stage import m, play

from maximus_server.controls import Control
from maximus_server.moved import has_moved, is_one_more


def click(y, label="Add row", x=107):
    return m.Action("click", x=x, y=y, target=m.Target(label, "button"))


def controls(*places, label="Add row"):
    other = (Control("Sort", "button", 257, y - 90) for y in places[:1])
    return (*(Control(label, "button", 107, y) for y in places), *other)


@pytest.mark.parametrize(
    ("before", "now", "at", "moved"),
    [
        ((230,), (320,), 320, True),
        ((230,), (230, 320), 320, False),  # a second one came
        ((100, 200, 300), (190, 290, 390), 290, False),  # all moved, and this was the second one all the time
        ((230, 330, 430), (320, 420, 520), 320, True),
        ((230, 330, 430), (330, 430), 330, False),  # the first one is gone, so the click worked
    ],
)
def test_the_first_of_a_name_stays_the_first(before, now, at, moved):
    assert has_moved(click(at), click(before[0]), controls(*before), controls(*now)) is moved


def test_without_names_nobody_can_tell():
    assert not has_moved(click(320), click(230), None, controls(320))
    assert not has_moved(click(320), click(230), controls(230), None)
    assert not has_moved(click(320, "Remove"), click(230), controls(230), controls(320))


@pytest.mark.parametrize(
    ("before", "now", "at", "one_more"),
    [
        ((300,), (300, 600), 600, True),
        ((300,), (300, 600), 300, False),  # the old one
        ((300,), (200, 400), 400, False),  # a new row on top pushed it down
        ((300, 500), (300, 500, 700), 700, True),
        ((300, 500), (100, 300, 700), 700, False),  # one of the old ones is not where it was
        ((900,), (850, 950), 850, False),  # it moved a little, and another one came
        ((300,), (300,), 600, False),
        ((300,), (300, 600), 450, False),  # beside both
    ],
)
def test_one_more_came_up_if_all_others_stayed(before, now, at, one_more):
    was, there = controls(*before)[:-1], controls(*now)[:-1]
    assert is_one_more(click(at), click(before[0]), was, there) is one_more


def test_none_came_up_if_something_else_moved():
    """The place of a single name tells that the page has moved, although "Pay" is at the old places by chance."""
    pays = [Control("Pay", "button", 500, y) for y in (300, 400, 500)]
    invoice = [Control("Invoice 1", "row", 100, y) for y in (300, 400)]
    first, new = click(300, "Pay"), m.Action("click", x=500, y=500, target=m.Target("Pay", "button"))
    first = m.Action("click", x=500, y=300, target=first.target)
    assert is_one_more(new, first, (*pays[:2], invoice[0]), (*pays, invoice[0]))
    assert not is_one_more(new, first, (*pays[:2], invoice[0]), (*pays, invoice[1]))
    unnamed = [Control("", "button", 50, y) for y in (300, 400)]
    assert is_one_more(new, first, (*pays[:2], unnamed[0]), (*pays, unnamed[1]))


def one_row(*, shows, check="unsure a1\nunsure goal", names=True, seconds=4.0):
    """The page moves 0.35 s after the click, and the row comes after ``shows`` seconds."""

    def answer(call):
        data = [part.data for one in call.messages for part in one.parts if hasattr(part, "data")]
        if data and data[-1] == b"row":
            return "done"
        return f'click 107 {320 if data and data[-1] == b"moved" else 230} button "Add row"\nwait'

    async def scene(s):
        s.obey = False

        def show(data, y):
            s.show(data, changed=(0, 0, 1000, 1000))
            if names:
                s.session.controls(m.Names(s.session.epoch, s.shown, controls(y)))

        show(b"page", 230)
        await s.say("add one row to the table", gap=1.2)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(0.35)
        show(b"moved", 320)
        await asyncio.sleep(shows)
        show(b"row", 320)
        await asyncio.sleep(seconds)

    return play(scene, [], then=answer, first=0.4, then_check=check)


@pytest.mark.parametrize("shows", [0.6, 1.5, 2.4])
def test_a_button_that_moved_is_not_pressed_again_while_its_effect_is_awaited(shows):
    assert len(one_row(shows=shows).actions) == 1


def test_a_button_that_moved_may_be_pressed_again_after_that():
    assert len(one_row(shows=9.0, seconds=0.1).actions) == 2


def test_a_button_that_its_own_effect_moves_is_pressed_as_often_as_needed():
    """ "Add row" stands below the table, so each new row pushes it down."""

    def answer(call):
        rows = int([p.data for one in call.messages for p in one.parts if hasattr(p, "data")][-1].split()[1])
        return f'click 107 {230 + 50 * rows} button "Add row"' if rows < 4 else "done"

    async def scene(s):
        s.obey, done = False, 0

        def show():
            s.show(b"rows %d" % done, changed=(0, 0, 1000, 1000))
            s.session.controls(m.Names(s.session.epoch, s.shown, controls(230 + 50 * done)))

        show()
        await s.say("add four rows to the table", gap=0.1)
        for _ in range(400):
            await asyncio.sleep(0.05)
            if len(s.actions) > done:
                done += 1
                s.finish(s.actions[-1]["id"], picture=False)
                await asyncio.sleep(0.2)
                show()

    def works(call):
        asked = re.findall(r"^___ (\S+)", call.messages[-1].text, re.MULTILINE)
        return "\n".join(f"yes {one}" for one in asked)

    assert len(play(scene, [], then=answer, first=0.4, then_check=works).actions) == 4
