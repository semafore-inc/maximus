"""A slow program, and a clock that ticks meanwhile. The clock is no reason to send a step a second time."""

import asyncio

import pytest
from stage import play

from maximus_server.changes import only_ticks
from maximus_server.seeing import Area, Frame

CLOCK, NEAR, HALF = (960, 0, 30, 10), (440, 180, 300, 200), (0, 0, 1000, 500)
CLICK, KEY = 'click 500 300 button "Bar"', "key cmd+b"


def slow(line, *, shows, first):
    """The effect shows ``shows`` seconds after the step, or never. The model wants the step until it sees that."""
    state = {"shown": 0}

    async def scene(s):
        s.obey, loop, done = False, asyncio.get_running_loop(), None

        def show(place):
            s.show(b"%d %d" % (state["shown"], s.shown), changed=place)

        async def clock():
            while True:
                show(CLOCK)
                await asyncio.sleep(0.4)

        moves = asyncio.create_task(clock())
        await asyncio.sleep(4)
        await s.say("make a bar chart")
        for _ in range(int(16 / 0.05)):
            for name in list(s.out):
                s.finish(name, picture=False)
                done = done or loop.time()
            if done and shows and not state["shown"] and loop.time() >= done + shows:
                state["shown"] = 1
                show(NEAR)
            await asyncio.sleep(0.05)
        moves.cancel()

    def sees(call):
        pictures = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
        return bool(pictures) and pictures[-1].startswith(b"1")

    return play(
        scene,
        then=lambda call: "done" if sees(call) else line,
        then_check=lambda call: "yes a1\nyes goal" if sees(call) else "unsure a1",
        first=first,
        seconds=0,
    )


@pytest.mark.parametrize("line", [CLICK, KEY])
@pytest.mark.parametrize("first", [0.2, 0.6, 1.5])
@pytest.mark.parametrize("shows", [2.5, 3.5, None])
def test_a_slow_step_goes_out_once(line, first, shows):
    assert len(slow(line, first=first, shows=shows).actions) == 1


@pytest.mark.parametrize(("tick", "first"), [(0.4, 0.6), (0.4, 1.5), (0.4, 4), (1, 1.5), (3, 1), (3, 2.5)])
def test_nor_does_a_later_step_of_the_request(tick, first):
    """The picture of such a step is forgotten long before the program has reacted."""
    ran = []

    async def scene(s):
        s.obey = False

        async def clock():
            while True:
                s.show(b"%d" % s.shown, changed=CLOCK)
                await asyncio.sleep(tick)

        moves = asyncio.create_task(clock())
        await asyncio.sleep(12)
        await s.say("open it and make a bar chart")
        for _ in range(int(40 / 0.05)):
            for name in list(s.out):
                s.finish(name, picture=False)
                ran.append(name)
                if len(ran) == 1:
                    s.show(b"open", changed=HALF)
            await asyncio.sleep(0.05)
        moves.cancel()

    def then(call):
        return CLICK if ran else 'click 100 800 button "Open"'

    unsure = "\n".join(f"unsure a{n}" for n in range(1, 99))
    s = play(scene, then=then, then_check=unsure, first=first, seconds=0)
    assert s.labels == ["Open", "Bar"]
    assert s.said == ['I have clicked "Bar" once and see no change. Shall I do it again?']


@pytest.mark.parametrize("line", ['click 200 800 button "+"', "key cmd+z", "key space"])
@pytest.mark.parametrize("redraws", [1, 2])
def test_a_small_effect_that_flickers_is_no_clock(line, redraws):
    async def scene(s):
        s.obey = False
        await asyncio.sleep(1)
        await s.say("press it three times")
        for _ in range(int(30 / 0.05)):
            for name in list(s.out):
                s.finish(name, picture=False)
                for _ in range(redraws):
                    await asyncio.sleep(0.2)
                    s.show(b"%d" % s.shown, changed=(700, 100, 60, 30))
            await asyncio.sleep(0.05)

    def then(call):
        text = " ".join(one.text for one in call.messages if one.role == "user")
        return "done" if "a3 done" in text else line

    check = "unsure a1\nunsure a2\nunsure a3\nyes goal"
    assert len(play(scene, then=then, then_check=check, first=1, seconds=0).actions) == 3


def picture(number, *places, since=0):
    areas = tuple(Area(*place, n) for n, place in places)
    return Frame(number, 0, 1, "image/png", b"%d" % number, areas, since)


def ticking(until, place=CLOCK, after=0):
    return [(n, place) for n in range(after + 1, until + 1)]


BEFORE = picture(5, *ticking(5))
STILL = picture(5)


@pytest.mark.parametrize(
    ("first", "now", "steps", "expected"),
    [
        (BEFORE, picture(8, *ticking(8)), [5], True),
        (BEFORE, picture(12, *ticking(12)), [5, 6, 7, 8], True),  # it ticked often enough before them
        (BEFORE, picture(8, *ticking(8, after=5), since=5), [5], True),  # the first picture knows the rest
        (BEFORE, picture(8, *ticking(7), (8, NEAR)), [5], False),  # something else changed too
        (
            BEFORE,
            picture(8, *ticking(8)),
            [1, 2, 3, 5],
            False,
        ),  # steps of an earlier request may have done it
        (STILL, picture(9, *ticking(9, after=5)), [5], False),  # it began with the step, so that did it
        (picture(5, (2, NEAR)), picture(7, (2, NEAR), (7, NEAR)), [1, 5], False),  # a switch, turned twice
        (picture(5, *ticking(5, HALF)), picture(8, *ticking(8, HALF)), [5], False),  # too large to tell
        (BEFORE, picture(8, *ticking(8)[6:], since=6), [5], False),  # nobody knows what changed before that
        (BEFORE, picture(5, *ticking(5)), [5], False),
        (BEFORE, Frame(8, 0, 1, "image/png", b"8"), [5], False),
    ],
)
def test_what_changed_before_the_steps_too_moves_by_itself(first, now, steps, expected):
    assert only_ticks(5, now, first, steps) is expected
