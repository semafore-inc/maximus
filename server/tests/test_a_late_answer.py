"""Some models take many seconds. What showed on the screen meanwhile counts, however late the answer is."""

import asyncio

import pytest
from stage import play

SEND, RETURN = 'click 500 900 button "Send"', "key enter"
CLOCK, CLOSE, FAR = (960, 0, 30, 10), (450, 850, 100, 100), (100, 100, 40, 20)
SLOW = [0.4, 1.6, 2.6, 3.0, 4.0, 6.0, 10.0]


def with_a_clock(line, *, first, shows, count=1, changed=CLOSE, areas=True, ticks=0.4, check="unsure a1"):
    """A clock moves all the time. Each step shows after ``shows`` seconds. The model wants ``count`` of them."""

    def answer(call):
        seen = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
        return "done" if seen and int(seen[-1].split()[0]) >= count else line

    async def scene(s):
        s.obey, loop, state = False, asyncio.get_running_loop(), {"shown": 0, "done": 0}

        def show(place):
            s.show(b"%d %d" % (state["shown"], s.shown), changed=place if areas else None)

        def effect():
            state["shown"] += 1
            show(changed)

        async def clock():
            while True:
                await asyncio.sleep(ticks)
                show(CLOCK)

        s.show(b"0 0")
        moves = asyncio.create_task(clock()) if ticks else None
        await s.say("do it please", gap=0.1)
        for _ in range(int((first + 4) * (2 * count + 1) / 0.05)):
            for step in s.actions[state["done"] :]:
                state["done"] += 1
                s.finish(step["id"], picture=False)
                loop.call_later(shows, effect)
            await asyncio.sleep(0.05)
        if moves is not None:
            moves.cancel()

    def look(call):
        """An honest check: the newest picture shows whether it worked."""
        seen = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
        shown = int(seen[-1].split()[0]) if seen else 0
        if not shown:
            return "unsure a1"
        return "\n".join(one for one in check.splitlines() if int(one.split(" a")[1]) <= shown)

    return play(scene, then=answer, first=first, then_check=look, seconds=1)


@pytest.mark.parametrize("line", [SEND, RETURN])
@pytest.mark.parametrize("first", SLOW)
@pytest.mark.parametrize("shows", [0.3, 0.5, 0.9])
@pytest.mark.parametrize("changed", [CLOSE, FAR])
@pytest.mark.parametrize("areas", [True, False])
@pytest.mark.parametrize("check", ["unsure a1", "", "yes a1"])
def test_a_step_does_not_go_out_again(line, first, shows, changed, areas, check):
    s = with_a_clock(line, first=first, shows=shows, changed=changed, areas=areas, check=check)
    assert len(s.actions) == 1


@pytest.mark.parametrize("line", [SEND, RETURN])
@pytest.mark.parametrize("first", SLOW)
@pytest.mark.parametrize("shows", [0.3, 0.5, 0.9])
@pytest.mark.parametrize("changed", [CLOSE, FAR])
def test_nor_if_it_shows_where_the_one_before_it_did(line, first, shows, changed):
    """An older app: "Send" goes out again only if the check has seen the one before it.

    For a very slow model, the picture from before it may be gone by then. The person is asked instead.
    """
    yes = "yes a1\nyes a2\nyes a3"
    s = with_a_clock(line, first=first, shows=shows, count=3, changed=changed, check=yes)
    asked = line == SEND and first > 4 and s.states[-1][0] == "asking"
    assert len(s.actions) == 3 or asked


@pytest.mark.parametrize("line", ['click 500 900 button "Add row"', "key cmd+z"])
@pytest.mark.parametrize("first", SLOW)
@pytest.mark.parametrize("ticks", [0, 0.4])
def test_the_same_step_five_times_is_done_five_times(line, first, ticks):
    """At most one look for each step, and nobody is asked."""
    s = with_a_clock(
        line, first=first, shows=0.2, count=5, ticks=ticks, check="yes a1\nyes a2\nyes a3\nyes a4"
    )
    assert len(s.actions) == 5
    assert not any(state == "asking" for state, _ in s.states)
    assert len(s.model.asked) <= 11
