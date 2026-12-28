"""Something else moves on the screen, such as a clock. It proves no effect, and it hides none."""

import asyncio

import pytest
from stage import play

SENDS = [
    'click 500 900 button "Send"',
    'click 500 900 button "Pay"',
    'click 500 900 button "Delete"',
    'click 500 900 button "Add row"',
    "key enter",
    "key cmd+v",
]
CLOCK, NEAR, FAR = (960, 0, 30, 10), (450, 850, 100, 100), (100, 100, 40, 20)


def works_once(line, *, clock, shows, changed, check, areas=True):
    """The clock moves after ``clock`` seconds and the effect shows after ``shows``. The model wants it once."""

    def answer(call):
        seen = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
        return "done" if seen and seen[-1].startswith(b"sent") else line

    async def scene(s):
        s.obey, loop, look = False, asyncio.get_running_loop(), [b"open"]

        def show(place, new=None):
            look[0] = new or look[0]
            s.show(look[0] + b" %d" % s.shown, changed=place if areas else None)

        s.show(b"open")
        await s.say("do it once please")
        began, done = loop.time(), 0
        while loop.time() < began + 9:
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False)
                loop.call_later(clock, show, CLOCK)
                loop.call_later(shows, show, changed, b"sent")
            await asyncio.sleep(0.05)

    return play(scene, then=answer, first=0.4, then_check=check, seconds=1)


@pytest.mark.parametrize("line", SENDS)
@pytest.mark.parametrize("check", ["unsure a1\nunsure goal", ""])
@pytest.mark.parametrize(("clock", "shows"), [(0.1, 0.7), (0.1, 2.0), (0.3, 0.9), (0.6, 0.8)])
@pytest.mark.parametrize("changed", [NEAR, FAR])
def test_a_step_goes_out_once_if_its_effect_shows_while_the_model_writes(line, check, clock, shows, changed):
    assert len(works_once(line, clock=clock, shows=shows, changed=changed, check=check).actions) == 1


@pytest.mark.parametrize("line", SENDS)
def test_also_if_nobody_says_which_part_is_new(line):
    s = works_once(line, clock=0.1, shows=0.7, changed=NEAR, check="unsure a1\nunsure goal", areas=False)
    assert len(s.actions) == 1


def many(count, line, *, changed, check, areas=True):
    """The model wants a step ``count`` times, and each one shows after 0.2 s."""

    def answer(call):
        seen = [p.data for one in call.messages for p in one.parts if hasattr(p, "data")]
        return "done" if seen and int(seen[-1]) >= count else line

    async def scene(s):
        s.obey, done = False, 0
        s.show(b"0")
        await s.say("go on until it is right", gap=0.1)
        for _ in range(1200):
            await asyncio.sleep(0.05)
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False)
                await asyncio.sleep(0.2)
                s.show(b"%d" % done, changed=changed if areas else None)
            if s.states[-1][0] in ("done", "asking", "failed"):
                break

    return play(scene, then=answer, first=0.4, then_check=check, seconds=1)


@pytest.mark.parametrize("areas", [True, False])
@pytest.mark.parametrize("changed", [NEAR, FAR])
@pytest.mark.parametrize("line", ['click 500 900 button "+"', "key cmd+z"])
def test_nobody_is_asked_while_the_screen_changes_with_each_step(line, changed, areas):
    """Also if the check can never tell."""
    s = many(10, line, changed=changed, check="", areas=areas)
    assert len(s.actions) == 10
    assert not any(state == "asking" for state, _ in s.states)


def test_a_yes_holds_for_the_rest_of_the_request():
    """A film moves all the time, and the step does nothing that anybody can see."""

    async def film(s, seconds):
        for _ in range(int(seconds / 0.25)):
            for name in list(s.out):
                s.finish(name, picture=False)
            s.show(changed=CLOCK)
            await asyncio.sleep(0.25)

    async def scene(s):
        s.obey = False
        s.show(b"open")
        await s.say("turn it on", gap=0.1)
        await film(s, 15)
        assert s.states[-1][0] == "asking"
        s.before = len(s.actions)
        await s.say("yes go on", utterance="u2", gap=0.1)
        await film(s, 14)

    s = play(scene, then='click 500 300 checkbox "Dark mode"', then_check="yes again")
    assert s.before == 1  # a second click would turn it off again, so the person decides after the first
    assert len(s.actions) > 5
    assert [state for state, _ in s.states].count("asking") == 1


@pytest.mark.parametrize("how", ["key enter", 'click 900 900 button "Send"'])
def test_the_same_order_again_is_done_again(how):
    """A new and clear order needs no "again" and no question. The device asks before a message anyway."""
    order = f'click 500 900 field "Message to Lee"\ntype field "Message to Lee" "👍"\n{how}\ndone'

    async def scene(s):
        await s.say("send Lee a thumbs up")
        await asyncio.sleep(12)
        await s.say("send Lee a thumbs up", utterance="u2")

    s = play(scene, [order, order], then="done", seconds=12)
    assert (
        len([a for a in s.actions if a["kind"] == "key" or a.get("target", {}).get("label") == "Send"]) == 2
    )


def calculator(text):
    keys = "1234567890+="
    return "\n".join(f'click {100 + 70 * keys.index(key)} 500 button "{key}"' for key in text)


def test_the_same_key_of_a_calculator_with_others_in_between_goes_out_at_once():
    async def scene(s):
        await s.say("type it into the calculator")

    s = play(scene, [calculator("5+5=") + "\ndone"], seconds=8)
    assert s.labels == ["5", "+", "5", "="]
    assert len(s.model.asked) == 1


def test_the_same_click_twice_in_a_row_needs_a_look():
    """That may as well be a slip of the model, and "Add row" twice is a row too many."""

    async def scene(s):
        await s.say("add a row")

    twice = 'click 500 900 button "Add row"\n' * 2
    s = play(scene, [twice, "done"], then="done", seconds=8)
    assert s.labels == ["Add row"]
