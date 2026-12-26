"""The made-up tasks of :mod:`bench.everyday` have to be right themselves, or the table means nothing."""

import pytest

from bench.everyday import TASKS, Task, main, play
from maximus_server.lines import parse_line
from maximus_server.testing.virtual import run_virtual


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.kind)
def test_every_line_is_a_step(task: Task) -> None:
    assert all(parse_line(line).action for group in task.groups for line in group)


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.kind)
def test_an_ordinary_task_is_done_with_no_step_too_many(task: Task) -> None:
    how = run_virtual(play(task))
    assert how.finished, how


def test_the_table_adds_up(capsys: pytest.CaptureFixture[str]) -> None:
    main()
    table = capsys.readouterr().out
    steps = sum(len(group) for task in TASKS for group in task.groups)
    assert f"{len(TASKS)} of {len(TASKS)} finished" in table
    assert f"{steps} of {steps}" in table


def test_how_it_compares() -> None:
    """No more questions than before the rules about repeats: 81 on the main branch at 2b2ac1d."""
    assert sum(run_virtual(play(task)).questions for task in TASKS) < 81
