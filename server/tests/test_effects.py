"""Every step is issued, executed, confirmed, uncertain, or it did nothing; and each kind expects its effect.

One more of a step that would do it twice waits while nobody knows what the first one did.
"""

import asyncio

import pytest
from stage import Stage, play

from maximus_server.controls import Control
from maximus_server.effects import DOUBLES, Effect, Expects, Seen, expected, seen
from maximus_server.lines import parse_line


def action(line):
    found = parse_line(line).action
    assert found is not None, line
    return found


# ---- what a step is expected to change -------------------------------------------------------------

EXPECTED = [
    ('click 100 200 button "Add row"', Expects.COUNT),
    ('click 100 200 button "+"', Expects.COUNT),
    ('click 100 200 button "New folder"', Expects.COUNT),
    ('click 100 200 checkbox "Milk"', Expects.SWITCH),
    ('click 100 200 switch "Dark"', Expects.SWITCH),
    ('type field "Name" "Ada"', Expects.TEXT),
    ("key tab", Expects.FOCUS),
    ("key shift+tab", Expects.FOCUS),
    ('click 100 200 text_field "Search"', Expects.FOCUS),
    ('click 100 200 menu_bar_item "File"', Expects.OPENS),
    ('click 100 200 pop_up_button "Font"', Expects.OPENS),
    ('right 100 200 row "Invoice"', Expects.OPENS),
    ('click 100 200 row "Downloads"', Expects.VIEW),
    ('click 100 200 tab "Sent"', Expects.VIEW),
    ('click 100 200 link "Pricing"', Expects.VIEW),
    ('double 100 200 row "Report"', Expects.VIEW),
    ('open "Notes"', Expects.VIEW),
    ("scroll 500 500 0 -300", Expects.MOVES),
    ("key down", Expects.MOVES),
    ("key pagedown", Expects.MOVES),
    ('click 100 200 button "Send"', Expects.SENDS),
    ('click 100 200 button "Delete"', Expects.SENDS),
    ("key enter", Expects.SENDS),
    ("key cmd+enter", Expects.SENDS),
    ("key cmd+v", Expects.KEY),
    ("key delete", Expects.KEY),
    ("key a", Expects.KEY),
    ("key cmd+c", Expects.HIDDEN),
    ("key cmd+a", Expects.HIDDEN),
    ('click 100 200 button "Larger"', Expects.CHANGE),
    ('click 100 200 thing "Whatever"', Expects.CHANGE),
    ('point 100 100 "Here"', Expects.NOTHING),
]


@pytest.mark.parametrize(("line", "expects"), EXPECTED)
def test_each_kind_of_step_expects_its_effect(line, expects):
    assert expected(action(line)) is expects


def test_the_real_control_decides_what_a_click_expects():
    there = (Control("Dark", "check box", 100, 200),)
    assert expected(action('click 100 200 button "Dark"'), there) is Expects.SWITCH
    assert (
        expected(action('click 100 200 row "Pay now"'), (Control("Pay now", "button", 100, 200),))
        is Expects.SENDS
    )


def test_the_core_knows_best_whether_a_step_is_out():
    assert expected(action('click 100 200 button "Überweisen"'), serious=True) is Expects.SENDS
    assert expected(action('click 100 200 button "Larger"'), serious=False) is Expects.CHANGE


def test_one_more_would_double_an_add_a_switch_a_text_a_key_and_what_sends():
    assert {Expects.COUNT, Expects.SWITCH, Expects.TEXT, Expects.KEY, Expects.SENDS} == DOUBLES
    for line, expects in EXPECTED:
        assert Effect(expects, Seen.UNCERTAIN).doubles == (expects in DOUBLES), line


# ---- how much is known -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "verdict", "has_time", "clear", "state"),
    [
        ("sent", None, False, False, Seen.ISSUED),
        ("done", None, True, False, Seen.EXECUTED),
        ("done", None, True, True, Seen.CONFIRMED),
        ("done", None, False, True, Seen.CONFIRMED),
        ("done", "yes", False, False, Seen.CONFIRMED),
        ("done", None, False, False, Seen.UNCERTAIN),
        ("done", "unsure", False, False, Seen.UNCERTAIN),
        ("done", "no", False, False, Seen.NOTHING),
        ("unknown", None, False, False, Seen.UNCERTAIN),
        ("unknown", "yes", False, False, Seen.CONFIRMED),
        ("unknown", "no", False, False, Seen.NOTHING),
        ("stale", None, False, False, Seen.NOTHING),
        ("cancelled", None, False, False, Seen.NOTHING),
        ("denied", None, False, False, Seen.NOTHING),
        ("refused", None, False, False, Seen.NOTHING),
        ("failed", None, False, False, Seen.NOTHING),
    ],
)
def test_a_step_is_in_one_state(status, verdict, has_time, clear, state):
    assert seen(status, verdict, has_time=has_time, clear=clear) is state


def test_a_serious_step_that_failed_late_may_be_out():
    assert seen("failed", None, has_time=False, clear=False, serious=True) is Seen.UNCERTAIN


@pytest.mark.parametrize("state", list(Seen))
def test_only_a_step_that_doubles_waits_and_only_while_nobody_knows(state):
    waits = state in (Seen.ISSUED, Seen.EXECUTED, Seen.UNCERTAIN)
    assert Effect(Expects.COUNT, state).must_wait == waits
    assert not Effect(Expects.VIEW, state).must_wait
    assert Effect(Expects.COUNT, state).is_settled == (not waits)


def test_an_effect_cannot_be_changed():
    with pytest.raises(AttributeError):
        Effect(Expects.COUNT, Seen.ISSUED).state = Seen.CONFIRMED


# ---- in a session ----------------------------------------------------------------------------------

ADD = 'click 300 300 button "Add row"\n'
ROW = 'click 300 300 row "Reports"\n'
CLOCK = (900, 10, 50, 20)


class SlowCheck(Stage):
    """Its checker needs longer than the model, so the model writes the step again before any verdict."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.check_model._first = 5.0


def beside_a_clock(line, check, *, seconds=14, then=None, stage=None):
    """The step runs, and from then on only a clock far away changes: nobody can tell what the step did."""

    async def scene(s):
        s.obey = False
        s.show(b"0", changed=CLOCK)
        s.show(b"1", changed=CLOCK)
        s.type("add a row")
        done = 0
        for tick in range(seconds * 2):
            await asyncio.sleep(0.5)
            while done < len(s.actions):
                done += 1
                s.finish(s.actions[done - 1]["id"], picture=False)
            s.show(b"t%d" % tick, changed=CLOCK)

    return play(scene, then=then or line, then_check=check, sees=False, seconds=1, stage=stage)


def told(s):
    return "\n".join(question.messages[-1].text for question in s.model.asked)


def test_an_add_does_not_go_out_again_while_nobody_knows_what_the_first_one_did():
    """The check cannot tell either, so the person decides."""
    s = beside_a_clock(ADD, "unsure a1")
    assert s.labels == ["Add row"]
    assert s.session.counters["held_uncertain"] >= 1
    assert s.said == ['I clicked "Add row", but I cannot see whether it worked. Shall I do it again?']
    assert s.states[-1][0] == "asking"


def test_the_model_hears_what_it_waits_for_until_the_check_has_looked():
    s = beside_a_clock(ADD, "unsure a1", stage=SlowCheck, seconds=20)
    assert s.labels == ["Add row"]
    assert 'not sent again: click "Add row" ran, and nothing shows yet whether it worked' in told(s)
    assert "If it did, one more of something is there. One more would do it twice" in told(s)
    assert s.said == ['I clicked "Add row", but I cannot see whether it worked. Shall I do it again?']


def test_it_goes_out_again_once_the_check_says_that_the_first_one_worked():
    """The count went up, and the model wants one more: that is a new step."""
    s = beside_a_clock(ADD, "\n".join(f"yes a{n}" for n in range(1, 30)), seconds=10)
    assert s.labels[:2] == ["Add row", "Add row"]
    assert s.session.counters["held_uncertain"] == 0


def test_it_goes_out_again_once_the_check_says_that_the_first_one_did_nothing():
    s = beside_a_clock(ADD, "no a1\nno a2", seconds=10)
    assert len(s.labels) == 2


def test_a_step_that_cannot_double_goes_out_twice_as_before():
    s = beside_a_clock(ROW, "unsure a1\nunsure a2", seconds=10)
    assert s.labels[:2] == ["Reports", "Reports"]
    assert s.session.counters["held_uncertain"] == 0
