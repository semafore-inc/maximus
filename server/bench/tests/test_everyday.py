"""The made-up tasks of :mod:`bench.everyday` have to be right themselves, or the table means nothing."""

from dataclasses import replace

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


@pytest.mark.parametrize("device", [{}, {"clock": True}, {"names": False}, {"areas": False, "clock": True}])
@pytest.mark.parametrize("slow", [0.0, 1.5])
@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.kind)
def test_the_thin_loop_does_each_task_with_no_step_too_many(
    task: Task, slow: float, device: dict[str, bool]
) -> None:
    how = run_virtual(play(replace(task, slow=task.slow + slow), thin=True, **device))
    assert how.finished, how


def test_the_table_adds_up(capsys: pytest.CaptureFixture[str]) -> None:
    main([])
    table = capsys.readouterr().out
    steps = sum(len(group) for task in TASKS for group in task.groups)
    assert f"{len(TASKS)} of {len(TASKS)} finished" in table
    assert f"{steps} of {steps}" in table


def test_the_table_of_the_thin_loop(capsys: pytest.CaptureFixture[str]) -> None:
    main(["--loop", "thin"])
    assert f"{len(TASKS)} of {len(TASKS)} finished" in capsys.readouterr().out


def test_how_it_compares() -> None:
    """No more questions than before the rules about repeats: 81 on the main branch at 2b2ac1d."""
    assert sum(run_virtual(play(task)).questions for task in TASKS) < 81


@pytest.mark.parametrize("slow", [0.0, 1.5])
@pytest.mark.parametrize("areas", [True, False])
@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.kind)
def test_a_slow_program_gets_no_step_too_many(task: Task, areas: bool, slow: float) -> None:
    how = run_virtual(play(replace(task, slow=task.slow + slow), areas=areas))
    assert how.finished, how


@pytest.mark.parametrize("areas", [True, False])
@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.kind)
def test_a_clock_that_moves_brings_no_step_too_many(task: Task, areas: bool) -> None:
    """Something else changes while the model writes. That is no effect of a step, and it hides none."""
    how = run_virtual(play(task, clock=True, areas=areas))
    assert how.finished, how


@pytest.mark.parametrize("areas", [True, False])
@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.kind)
def test_a_slow_program_under_a_clock_gets_no_step_too_many(task: Task, areas: bool) -> None:
    """Both at once: the effect of a step comes late, and a picture without it is always newer than the last.

    A step that the model writes again from a picture of before that effect is one too many.
    """
    how = run_virtual(play(replace(task, slow=task.slow + 1.5), clock=True, areas=areas))
    assert how.finished, how
