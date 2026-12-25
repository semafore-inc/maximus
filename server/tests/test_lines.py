"""The line format is strict: anything that is not exactly right is dropped, never repaired."""

import pytest

from maximus_server.lines import BadLine, LineAssembler, parse_line
from maximus_server.messages import Action, Target


@pytest.mark.parametrize(
    ("line", "action"),
    [
        ('click 512 340 button "Bar"', Action("click", x=512, y=340, target=Target("Bar", "button"))),
        ('double 1 2 cell "B2"', Action("double_click", x=1, y=2, target=Target("B2", "cell"))),
        ('right 0 1000 row "Q1"', Action("right_click", x=0, y=1000, target=Target("Q1", "row"))),
        (
            'drag 1 2 3 4 slider "Volume"',
            Action("drag", x=1, y=2, x2=3, y2=4, target=Target("Volume", "slider")),
        ),
        ("scroll 500 500 0 -300", Action("scroll", x=500, y=500, dx=0, dy=-300)),
        (
            'type field "Search" "it\'s \\"5\\"\\n"',
            Action("type", text='it\'s "5"\n', target=Target("Search", "field")),
        ),
        ("key cmd+shift+s", Action("key", keys=("cmd", "shift", "s"))),
        ("key enter", Action("key", keys=("enter",))),
        ('open "Numbers"', Action("open_app", app="Numbers")),
        ("point 5 6", Action("point", x=5, y=6)),
        ('highlight 5 6 7 8 "Here"', Action("highlight", x=5, y=6, w=7, h=8, text="Here")),
        ('circle 5 6 "Here"', Action("circle", x=5, y=6, text="Here")),
        ("arrow 1 2 3 4", Action("arrow", x=1, y=2, x2=3, y2=4)),
        ('note "Hi"', Action("note", text="Hi")),
        ('note 9 8 "Hi"', Action("note", x=9, y=8, text="Hi")),
        ("clear", Action("clear")),
        ("clear a1 a22", Action("clear", ids=("a1", "a22"))),
    ],
)
def test_actions(line, action):
    parsed = parse_line(line)
    assert parsed.verb == "act"
    assert parsed.action == action


@pytest.mark.parametrize(
    ("line", "verb", "text"),
    [
        ("wait", "wait", None),
        ('wait ""', "wait", None),
        ('wait "the page has loaded"', "wait", "the page has loaded"),
        ("ignore", "ignore", None),
        ("done", "done", None),
        ('done "Moved."', "done", "Moved."),
        ('ask "Which one?"', "ask", "Which one?"),
        ('say "On it"', "say", "On it"),
        ('title "Bar chart"', "title", "Bar chart"),
        ('change "Use blue"', "change", "Use blue"),
        ('fail "No chart"', "fail", "No chart"),
    ],
)
def test_other_lines(line, verb, text):
    parsed = parse_line(line)
    assert (parsed.verb, parsed.text, parsed.action) == (verb, text, None)


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("Sure, I will click it", "unknown_verb"),
        ("```", "unknown_verb"),
        ('CLICK 1 2 button "a"', "unknown_verb"),
        ("click 512 340", "wrong_fields"),
        ('click 512 340 button "Bar" "extra"', "wrong_fields"),
        ('click 512 button "Bar"', "wrong_fields"),
        ('click 1001 340 button "Bar"', "out_of_range"),
        ('click -1 340 button "Bar"', "out_of_range"),
        ('click 51.2 340 button "Bar"', "bad_number"),
        ('click 0x1 340 button "Bar"', "bad_number"),
        ('click ٣ 340 button "Bar"', "bad_number"),
        ('click 1 2 Button! "Bar"', "bad_text"),
        ('click 1 2 button "Bar', "bad_text"),
        ('click 1 2 button ""', "bad_text"),
        ('click 1 2 button "a\\nb"', "bad_text"),
        ('click 1 2 button "a\\qb"', "bad_text"),
        ('click 1 2 button"Bar"', "bad_text"),
        ("scroll 1 2 0 0", "out_of_range"),
        ("scroll 1 2 0 5000", "out_of_range"),
        ("key cmd+", "bad_key"),
        ("key s+cmd", "bad_key"),
        ("key cmd+cmd+s", "bad_key"),
        ("key hyper+s", "bad_key"),
        ("clear a1 <b>", "bad_text"),
        ('wait "x" "y"', "wrong_fields"),
        ("ask", "wrong_fields"),
        ("highlight 1 2 0 5", "out_of_range"),
        ('type field "A" "' + "x" * 5000 + '"', "too_long"),
        ('type field "A" "' + "\U0001f600" * 1100 + '"', "too_long"),
        ('say "\\ud800"', "bad_text"),
    ],
)
def test_bad_lines_are_refused_with_a_reason(line, reason):
    with pytest.raises(BadLine) as err:
        parse_line(line)
    assert err.value.reason == reason
    assert "Bar" not in str(err.value)  # reasons go to logs, so they never carry content


def test_a_line_is_ready_as_soon_as_it_ends():
    lines = LineAssembler()
    assert lines.feed("click 1 2 but") == []
    assert lines.feed('ton "A"\nkey') == ['click 1 2 button "A"']
    assert lines.feed(" enter\r\n\n  \nwait") == ["key enter"]
    assert lines.finish(complete=True) == ["wait"]
    assert lines.cut_off == 0


def test_a_cut_off_line_is_dropped_not_guessed():
    lines = LineAssembler()
    lines.feed('type field "To" "pri')
    assert lines.finish(complete=False) == []
    assert lines.cut_off == 1


def test_an_endless_line_is_dropped_and_the_next_one_still_works():
    lines = LineAssembler(max_chars=10)
    assert lines.feed("x" * 8) == []
    assert lines.feed("x" * 8) == []
    assert lines.feed("x\nwait\n") == ["wait"]
    assert lines.too_long == 1


def test_an_empty_reply_is_one_that_was_left_out():
    assert parse_line('done ""') == parse_line("done")


@pytest.mark.parametrize(
    "line", ['say ""', 'ask ""', 'fail ""', 'title ""', 'change ""', 'done "" ""', "done ''", 'done " "']
)
def test_every_other_empty_text_is_dropped(line):
    with pytest.raises(BadLine):
        parse_line(line)
