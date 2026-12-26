"""A step is for the screen that the model saw. If that has changed since, the model looks once more.

The model here needs a second for an answer, as a slow one on a server far away does.
"""

import asyncio

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.changes import has_changed
from maximus_server.lines import parse_line
from maximus_server.runtime import Options
from maximus_server.seeing import Area, Frame

SWITCH = 'click 500 300 checkbox "Dark mode"\n'
TEXT = 'type field "Message" "on my way"\n'
HOLD = "the screen has changed"


class Slow(Stage):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **{"first": 1.0, **kwargs})
        self.effect = False


def slow(scene, *args, **kwargs):
    return play(scene, *args, stage=Slow, **kwargs)


def held(s):
    return sum(HOLD in talk.messages[-1].text for talk in s.model.asked)


@pytest.mark.parametrize("late", [0.3, 0.5, 1.5, 2.5])
@pytest.mark.parametrize("sees", [True, False])
def test_a_moving_screen_is_no_effect(late, sees):
    """A video plays beside the box, and the box reacts late. A second click would undo the first."""

    async def scene(s):
        def model(talk):
            return SWITCH if not s.effect else 'done "It is dark."'

        s.model._then = model
        await s.say("turn on dark mode", gap=0)
        for _ in range(60):
            clicked = [at for at, t, _ in s.events if t == m.ACTION]
            s.effect = bool(clicked) and asyncio.get_running_loop().time() - clicked[0] > late
            s.show()
            await asyncio.sleep(0.25)

    checks = "yes a1\nyes goal" if sees else "unsure a1\nyes goal"
    s = slow(scene, then_check=checks)
    assert s.labels == ["Dark mode"]
    assert s.states[-1][0] == "done"


def test_a_step_that_did_nothing_may_go_again():
    async def scene(s):
        await s.say("turn on dark mode")

    s = slow(scene, [SWITCH] * 3, then="done", then_check="unsure a1\nunsure a2\nyes goal", seconds=30)
    assert s.labels == ["Dark mode", "Dark mode"]
    at = [at for at, t, _ in s.events if t == m.ACTION]
    assert at[1] - at[0] > 3


@pytest.mark.parametrize(
    "answer", [TEXT, TEXT + "key enter\n", "key enter\n", SWITCH, 'click 5 5 button "Send"\n']
)
def test_another_window_came_to_the_front_meanwhile(answer):
    async def scene(s):
        await s.say("turn on dark mode and write on my way and send it to Bob", gap=0.2)
        s.show(b"a chat with Ana")
        await asyncio.sleep(1.5)

    s = slow(scene, [answer], then='ask "Which chat?"')
    assert s.actions == []
    assert held(s) == 1
    assert s.states[-1][0] == "asking"


def test_the_same_step_for_the_new_screen_goes_out_at_once():
    async def scene(s):
        await s.say("turn on dark mode", gap=0.2)
        s.show(b"a notice in a corner")

    s = slow(scene, then=lambda t: "done" if "a1 done" in t.messages[-1].text else SWITCH, seconds=15)
    assert s.labels == ["Dark mode"]
    assert s.actions[0]["frame"] == 2


@pytest.mark.parametrize("answer", [SWITCH, TEXT])
def test_a_screen_that_never_rests_does_not_stop_the_work(answer):
    async def scene(s):
        await s.say("turn on dark mode and write on my way", gap=0.1)
        for _ in range(100):
            s.show()
            await asyncio.sleep(0.1)

    s = slow(scene, then=lambda t: "done" if "a1 done" in t.messages[-1].text else answer, seconds=10)
    assert len(s.actions) == 1
    assert held(s) <= 2
    assert s.states[-1][0] == "done"


def test_what_our_own_first_step_changes_does_not_hold_the_second():
    async def scene(s):
        await s.say("turn on dark mode and write on my way")

    s = play(scene, ['click 9 9 field "Message"\n' + TEXT + "done"], per_piece=0.02)
    assert len(s.actions) == 2
    assert len(s.model.asked) == 1


def test_a_step_that_waited_for_the_end_of_the_sentence():
    async def scene(s):
        await s.say("make the list tidy", final=False, gap=1)
        s.show(b"a chat with Ana")
        assert s.session._gate.queue
        await s.say("make the list tidy")

    s = play(scene, ['click 5 5 button "Tidy"\n'], then='ask "To Ana?"')
    assert s.actions == []
    assert s.states[-1][0] == "asking"


def test_a_picture_that_looks_the_same_changes_nothing():
    async def scene(s):
        s.show(b"same")
        await s.say("turn on dark mode", gap=0.2)
        s.show(b"same")

    s = slow(scene, [SWITCH], then="done")
    assert held(s) == 0
    assert s.labels == ["Dark mode"]


# ---- pictures of which only the changed areas came


def picture(number, *areas, since=0):
    return Frame(number, 0, 1, "", b"%d" % number, tuple(Area(*a) for a in areas), since)


def step(line):
    return parse_line(line.strip()).action


@pytest.mark.parametrize(
    ("line", "areas", "changed"),
    [
        (SWITCH, [(900, 0, 100, 20, 2)], False),  # the clock
        (SWITCH, [(480, 290, 40, 20, 2)], True),  # the box itself
        (SWITCH, [(0, 0, 1000, 1000, 2)], True),
        (SWITCH, [(0, 0, 1000, 1000, 1)], False),  # from before the picture that the model saw
        (TEXT, [(300, 800, 2, 20, 2)], False),  # a caret that blinks
        (TEXT, [(300, 100, 600, 700, 2)], True),  # another chat
        ("key enter", [(400, 400, 200, 200, 2)], True),  # a dialog
        ('drag 100 100 800 800 image "Cat"', [(790, 790, 20, 20, 2)], True),
    ],
)
def test_where_it_changed(line, areas, changed):
    assert has_changed(picture(1), picture(3, *areas, since=1), step(line)) is changed


def test_what_is_not_known_counts_as_changed():
    assert has_changed(picture(1), picture(3, since=2), step(SWITCH))
    assert has_changed(Frame(1, 0, 1, "", b"a"), Frame(2, 0, 1, "", b"b"), step(SWITCH))
    assert has_changed(Frame(1, 0, 1, "", b"a"), Frame(2, 0, 2, "", b"a"), step(SWITCH))
    assert not has_changed(Frame(1, 0, 1, "", b"a"), Frame(2, 0, 1, "", b"a"), step(SWITCH))


def test_the_clock_costs_no_question():
    async def scene(s):
        await s.say("turn on dark mode", gap=0.2)
        s.shown += 1
        s.session.picture(picture(s.shown, (900, 0, 100, 20, s.shown), since=1))

    s = slow(scene, [SWITCH], then="done")
    assert held(s) == 0
    assert s.labels == ["Dark mode"]


def test_a_double_click_on_purpose():
    async def scene(s):
        await s.say("click plus three times")

    plus = 'click 50 50 button "Plus"\n'
    s = play(scene, [plus, plus, plus], then="done", seconds=6, options=Options())
    assert s.labels == ["Plus"] * 3
