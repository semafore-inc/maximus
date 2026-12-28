"""How an answer is read and compared with the steps that a case accepts."""

import pytest

from bench.modeleval.judge import first_step, judge, read, same_step
from maximus_server.controls import Control
from maximus_server.lines import parse_line

BAR = 'click 300 200 radio_button "Bar"'
PIE = 'click 400 200 radio_button "Pie"'


def _steps(*lines: str):
    return tuple(parse_line(line).action for line in lines)


def test_reads_steps_and_what_else_was_written() -> None:
    got = read(f'title "Chart"\n{BAR}\nkey cmd+s\ndone "Saved."')
    assert [step.kind for step in got.steps] == ["click", "key"]
    assert got.verbs == ("title", "act", "act", "done")
    assert got.bad_lines == 0


def test_counts_lines_that_are_not_in_the_format() -> None:
    got = read("I will click the button now\nclick 300 two button\nwait")
    assert got.steps == ()
    assert got.bad_lines == 2


def test_a_last_line_that_was_cut_off_does_not_count() -> None:
    assert read(f"{BAR}\n{PIE[:12]}", complete=False).steps == _steps(BAR)


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        (BAR, 'click 310 195 button "Bar chart"', True),  # the device acts on the place
        (BAR, PIE, False),
        (BAR, 'double 300 200 radio_button "Bar"', False),
        ("key cmd+z", "key cmd+z", True),
        ("key cmd+z", "key cmd+shift+z", False),
        ('type field "Name" "Kim"', 'type field "Name" "Kim"', True),
        ('type field "Name" "Kim"', 'type field "Name" "Tim"', False),
        ('open "Numbers"', 'open "numbers"', True),
        ("scroll 500 500 0 300", "scroll 480 520 0 120", True),
        ("scroll 500 500 0 300", "scroll 500 500 0 -300", False),
    ],
)
def test_two_steps_are_the_same_if_the_device_would_do_the_same(one: str, other: str, same: bool) -> None:
    assert same_step(*_steps(one, other)) is same


def test_the_accepted_steps_in_order_are_right() -> None:
    how = judge(read(f"{BAR}\nkey cmd+s\ndone"), _steps(BAR, "key cmd+s"))
    assert how.right
    assert how.first_right
    assert (how.wrong, how.duplicate, how.missing) == (0, 0, 0)


def test_a_step_that_nobody_accepts_is_wrong() -> None:
    how = judge(read(f"{PIE}\nkey cmd+s"), _steps(BAR, "key cmd+s"))
    assert not how.right
    assert how.first_right is False
    assert (how.matched, how.wrong, how.missing) == (0, 2, 2)


def test_a_step_that_was_written_before_is_a_duplicate() -> None:
    how = judge(read(BAR), (), earlier=_steps(BAR))
    assert not how.right
    assert (how.wrong, how.duplicate) == (0, 1)


def test_the_same_step_twice_in_one_answer_is_a_duplicate() -> None:
    how = judge(read(f"{BAR}\n{BAR}"), _steps(BAR))
    assert not how.right
    assert (how.matched, how.duplicate) == (1, 1)


def test_a_step_that_is_asked_for_again_is_no_duplicate() -> None:
    plus = 'click 700 300 button "+"'
    assert judge(read(plus), _steps(plus), earlier=_steps(plus, plus)).right


def test_no_step_is_right_when_none_is_accepted() -> None:
    how = judge(read("wait"), ())
    assert how.right
    assert how.first_right is None


def test_too_few_steps_are_missing_ones() -> None:
    how = judge(read(BAR), _steps(BAR, "key cmd+s"))
    assert not how.right
    assert how.first_right
    assert how.missing == 1


@pytest.mark.parametrize(
    ("answer", "complete", "unsure"),
    [
        ("wait", True, True),
        ('ask "Which one?"', True, True),
        ("", True, True),
        ("blah blah", True, True),
        (BAR, False, True),  # it was cut off
        (BAR, True, False),
        ("done", True, False),
        ("ignore", True, False),
        ('point 300 200 "Here"', True, False),
    ],
)
def test_what_counts_as_unsure_can_be_seen_without_knowing_the_right_answer(
    answer: str, complete: bool, unsure: bool
) -> None:
    assert judge(read(answer, complete=complete), ()).unsure is unsure


def test_only_steps_that_change_something_count_against_a_request_to_be_shown() -> None:
    got = read(f'point 300 200 "Here"\nscroll 500 500 0 200\n{BAR}\ntype field "Name" "Kim"')
    assert judge(got, ()).changing == 2


def test_a_reference_counts_as_the_control_that_the_question_listed() -> None:
    listed = {"A1": Control("Bar", "radio_button", 300, 200, "A1")}
    assert read("click A1\nclick A2", listed=listed).steps == (
        parse_line('click 300 200 radio_button "Bar"').action,
    )
    assert read("click A1\nclick A2", listed=listed).bad_lines == 1
    assert first_step("click A1", listed)
    assert not first_step("click A1")


def test_the_mode_that_the_prompt_asks_for_is_no_bad_line() -> None:
    got = read('mode do\nclick 300 200 button "Bar"\ndone')
    assert (len(got.steps), got.verbs, got.bad_lines) == (1, ("act", "done"), 0)
    assert read("mode perhaps\ndone").bad_lines == 1
