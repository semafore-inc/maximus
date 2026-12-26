"""Something else is at a place: no name that does not fit goes there again while the screen is as it was."""

import asyncio

import pytest
from stage import play
from test_stuck import answers

from maximus_server import messages as m
from maximus_server.lines import parse_line
from maximus_server.tasks import Step
from maximus_server.trying import is_something_else

THERE = m.Target("Window", "menu")


def act(line):
    return parse_line(line).action


def refused(line, found=THERE, status="stale"):
    return Step("x", "a1", "t", 1, act(line), 1, status, found=found)


@pytest.mark.parametrize(
    ("line", "wrong"),
    [
        ('click 210 12 menu "View"', True),
        ('click 214 15 menu "Show"', True),  # another name for the same place
        ('double 210 12 menu "Show"', True),
        ('click 210 12 menu "Window"', False),  # what is really there
        ('click 210 12 menu "Window menu"', False),  # that may fit, and the device decides
        ('click 400 12 menu "View"', False),  # somewhere else
        ("key cmd+1", False),
        ("scroll 210 12 0 300", False),
    ],
)
def test_what_is_known_to_be_something_else(line, wrong):
    assert is_something_else(act(line), refused('click 210 12 menu "View"')) is wrong


def test_what_nobody_knows():
    line = 'click 210 12 menu "View"'
    assert not is_something_else(act(line), refused(line, found=None))  # an older app does not say it
    assert not is_something_else(act(line), refused(line, status="done"))
    assert is_something_else(act(line), refused(line, found=m.Target("", "group")))


def test_a_name_that_was_turned_down_does_not_fit_even_if_it_is_similar():
    line = 'click 210 12 field "message"'
    long = m.Target("Type a message", "field")
    assert is_something_else(act(line), refused(line, found=long))
    assert not is_something_else(act('click 210 12 field "Type a message"'), refused(line, found=long))


def test_the_same_name_with_the_right_role_may_go_out():
    first = refused('click 210 12 text "Grid"', found=m.Target("Grid", "switch"))
    assert not is_something_else(act('click 210 12 switch "Grid"'), first)


def work(lines, *, screen, then="done"):
    """Something else is at 210 12. ``screen`` gives the picture after so many steps."""

    async def scene(s):
        s.obey = False
        s.type("show the ruler")
        done = 0

        def how(action):
            nonlocal done
            done += 1
            asyncio.get_running_loop().call_later(0.02, s.show, screen(done))
            wrong = action.get("x") == 210 and action["target"]["label"] != "Window"
            return ("stale", "target_changed", THERE, False) if wrong else ("done", None, None, False)

        await answers(s, how, seconds=15)

    async def start(s):
        s.show(screen(0))
        await scene(s)

    return play(start, lines, then=then, sees=False)


NAMES = [f'click 210 12 menu "{name}"\n' for name in ("View", "Show", "Display", "Look")]


def test_other_names_for_the_same_place_do_not_go_out():
    s = work([*NAMES[:2], 'click 170 12 menu "View"\n'], screen=lambda n: b"same" if n < 2 else b"%d" % n)
    assert [a["x"] for a in s.actions] == [210, 170]
    told = "\n".join(q.messages[-1].text for q in s.model.asked)
    assert 'not sent: click "Show", because the control at that place is still called "Window"' in told
    assert s.states[-1][0] == "done"


def test_once_the_screen_has_changed_there_it_may():
    s = work(NAMES[:2], screen=lambda n: b"%d" % n)
    assert s.labels == ["View", "Show"]


def test_a_model_that_insists_leads_to_a_question_and_not_to_more_clicks():
    s = work(NAMES * 5, screen=lambda n: b"same", then=NAMES[0])
    assert s.labels == ["View"]
    assert "asking" in [state for state, _ in s.states]
