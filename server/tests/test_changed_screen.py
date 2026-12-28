"""Text and keys are for the screen that the model saw. If that has changed since, it looks once more.

The model here needs a second for an answer, as a slow one on a server far away does.
"""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.changes import has_changed
from maximus_server.lines import parse_line
from maximus_server.seeing import Area, Frame

SWITCH = 'click 500 300 checkbox "Dark mode"\n'
TEXT = 'type field "Message" "on my way"\n'
HOLD = "the screen has changed"


def slow(scene, *args, **kwargs):
    return play(scene, *args, first=1.0, **kwargs)


def held(s):
    return sum(HOLD in talk.messages[-1].text for talk in s.model.asked)


@pytest.mark.parametrize("answer", [TEXT, TEXT + "key enter\n", "key enter\n"])
def test_another_window_came_to_the_front_meanwhile(answer):
    async def scene(s):
        await s.say("write on my way and send it to Bob", gap=0.2)
        s.show(b"a chat with Ana")
        await asyncio.sleep(1.5)

    s = slow(scene, [answer], then='ask "Which chat?"')
    assert s.actions == []
    assert held(s) == 1
    assert s.states[-1][0] == "asking"


def test_a_click_with_a_label_waits_for_no_other_picture():
    """The device compares the label with the real control."""

    async def scene(s):
        await s.say("turn on dark mode", gap=0.1)
        for _ in range(30):
            s.show()
            await asyncio.sleep(0.1)

    s = slow(scene, [SWITCH], then="done")
    assert held(s) == 0
    assert s.labels == ["Dark mode"]
    assert next(at for at, t, _ in s.events if t == m.ACTION) < 1.2


@pytest.mark.parametrize("answer", [TEXT, "key enter\n", "key down\n"])
def test_a_screen_that_never_rests_does_not_stop_the_work(answer):
    async def scene(s):
        await s.say("turn on dark mode and write on my way", gap=0.1)
        for _ in range(100):
            s.show()
            await asyncio.sleep(0.1)

    s = slow(scene, then=lambda t: "done" if "a1 done" in t.messages[-1].text else answer, seconds=10)
    assert len(s.actions) == 1
    assert held(s) == 1
    assert s.states[-1][0] == "done"


def test_what_our_own_first_step_changes_does_not_hold_the_second():
    async def scene(s):
        await s.say("turn on dark mode and write on my way")

    s = play(scene, ['click 9 9 field "Message"\n' + TEXT + "done"], per_piece=0.02)
    assert len(s.actions) == 2
    assert len(s.model.asked) == 1


def test_return_after_a_text_goes_out_at_once():
    async def scene(s):
        await s.say("write on my way and send it")

    s = play(scene, [TEXT + "key enter\n" + "done"])
    assert s.labels == ["Message", "key"]
    assert len(s.model.asked) == 1


@pytest.mark.parametrize("first", ['click 5 5 row "Ana"', "key cmd+t", 'open "Mail"', "key enter"])
@pytest.mark.parametrize("second", ["key delete", "key cmd+v", "key enter"])
def test_after_a_step_that_opens_something_a_key_needs_a_new_look(first, second):
    """Nobody knows yet what has the focus: a sheet may have opened, or another window."""

    async def scene(s):
        await s.say("open it and do the rest")

    if first == second:
        return
    s = play(scene, [f"{first}\n{second}\ndone"], then='ask "What now?"')
    assert len(s.actions) == 1
    assert len(s.model.asked) == 2
    assert "may have opened something" in s.heard_by_model()


def test_a_field_with_a_name_needs_none():
    async def scene(s):
        await s.say("write to Ana")

    s = play(scene, ['click 5 5 button "New message"\ntype field "To" "Ana"\ndone'])
    assert len(s.actions) == 2
    assert len(s.model.asked) == 1


def test_a_step_that_waited_for_the_end_of_the_sentence():
    async def scene(s):
        await s.say("make the list tidy", final=False, gap=1)
        assert s.session._gate.queue
        s.show(b"a chat with Ana")
        assert not s.session._gate.queue  # nobody waits for the end of the sentence with that look
        await s.say("make the list tidy")

    s = play(scene, ["key enter\n"], then='ask "To Ana?"')
    assert s.actions == []
    assert s.states[-1][0] == "asking"


def test_a_picture_that_looks_the_same_changes_nothing():
    async def scene(s):
        s.show(b"same")
        await s.say("write on my way", gap=0.2)
        s.show(b"same")

    s = slow(scene, [TEXT], then="done")
    assert held(s) == 0
    assert s.labels == ["Message"]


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
        await s.say("write on my way", gap=0.2)
        s.shown += 1
        s.session.picture(picture(s.shown, (900, 0, 100, 20, s.shown), since=1))

    s = slow(scene, [TEXT], then="done")
    assert held(s) == 0
    assert s.labels == ["Message"]


@pytest.mark.parametrize(
    ("areas", "changed"),
    [
        ([(960, 0, 40, 20)] * 60, False),  # a clock, for a minute
        ([(0, 0, 100, 100), (50, 0, 100, 100)], False),  # they overlap: 1.5 % and not 2 %
        ([(0, 0, 100, 100), (200, 0, 100, 100), (400, 0, 10, 100)], True),
        ([(0, 0, 100, 250)], True),
    ],
)
def test_what_changes_at_one_place_counts_once(areas, changed):
    saw = Frame(1, 0, 1, "image/png", b"a")
    now = Frame(99, 0, 1, "image/png", b"b", tuple(Area(*a, n) for n, a in enumerate(areas, 2)), 1)
    assert has_changed(saw, now, parse_line('click 500 700 button "OK"').action) is changed
