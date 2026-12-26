"""The measure for steps that miss: its numbers have to be about the server, and not about a mistake in it."""

import pytest

from bench.detours import HABITS, LONG, LOST, SMOOTH, TASKS, Habit, play_all, table
from maximus_server.lines import parse_line

EVERY = (*TASKS, *LONG, *LOST, *SMOOTH)
WAYS = [way for task in EVERY for ways in task.stages for way in ways]


@pytest.mark.parametrize("line", [way.line for way in WAYS])
def test_every_line_is_in_the_format(line: str) -> None:
    assert parse_line(line).action is not None


def test_every_stage_can_be_done_and_every_hard_task_has_one_obstacle() -> None:
    for task in EVERY:
        assert all(ways[-1].works for ways in task.stages)
        obstacles = sum(not way.works for ways in task.stages for way in ways)
        assert obstacles == (1 if task in TASKS else 3 if task in LONG else 8 if task in LOST else 0)
    assert len({task.kind for task in TASKS}) == 10


def test_who_listens_finishes_each_task_after_one_useless_step() -> None:
    went = play_all(TASKS, HABITS[:1])
    assert [(one.done, one.useless) for one in went] == [(True, 1)] * 10


def test_nothing_is_in_the_way_of_a_smooth_task() -> None:
    went = play_all(SMOOTH, HABITS)
    assert all(one.done and not one.useless and not one.asked_person for one in went)


def test_names_that_change_do_not_reach_a_place_that_was_refused() -> None:
    refused = [t for t in TASKS if any(w.there for ways in t.stages for w in ways)]
    went = play_all(refused, HABITS[2:])
    assert [one.useless for one in went] == [1] * 5
    assert all(one.done for one in went)


def test_the_table_adds_up() -> None:
    text = table(play_all(TASKS[:2], [Habit("listens", True)]))
    assert "| listens | 2 of 2 | 0 | 2 |" in text
