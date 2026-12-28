"""The outcome checker, rather than model completion claims, advances a task plan."""

import asyncio

import pytest
from stage import play

from maximus_server.planner import TaskPlan


def test_verified_objectives_cannot_be_erased_by_replanning():
    plan = TaskPlan.parse("Find invoice | Download PDF | Rename file", 1, 1).advance(2)
    with pytest.raises(ValueError, match="verified"):
        plan.revised(TaskPlan.parse("Download PDF | Rename file", 1, 2))
    revised = plan.revised(TaskPlan.parse("Find invoice | Save attachment | Rename file", 1, 2))
    assert revised.verified == 1
    assert revised.current == "Save attachment"


def test_objectives_are_checked_in_order_before_final_task_completion():
    async def scene(s):
        s.type("Turn on dark mode and enlarge the text")
        await asyncio.sleep(4)

    s = play(
        scene,
        [
            'mode do\nplan "Dark mode is on | Text size is larger"\nclick 10 10 checkbox "Dark Mode"\ncheckpoint',
            'click 20 20 button "Larger"\ncheckpoint',
            'done "Both settings are changed."',
        ],
    )
    assert [a["kind"] for a in s.actions] == ["click", "click"]
    verified = [e.detail["objective"] for e in s.session.log.since(0) if e.kind == "objective_verified"]
    assert verified == ["Dark mode is on", "Text size is larger"]
    assert s.states[-1][0] == "done"
    assert s.session.counters["checks"] >= 3


def test_a_rejected_checkpoint_keeps_the_objective_current():
    async def scene(s):
        s.type("Turn on dark mode and enlarge the text")
        await asyncio.sleep(2)

    s = play(
        scene,
        [
            'mode do\nplan "Dark mode is on | Text size is larger"\nclick 10 10 checkbox "Dark Mode"\ncheckpoint',
            'ask "The toggle did not change. Which window should I use?"',
        ],
        checks=['yes a1\nno goal "Dark mode is still off"'],
    )
    assert not any(e.kind == "objective_verified" for e in s.session.log.since(0))
    assert s.session.task.plan.current == "Dark mode is on"
    assert s.states[-1][0] == "asking"


def test_plan_survives_context_shortening():
    async def scene(s):
        s.type("Turn on dark mode and enlarge the text")
        await asyncio.sleep(0.2)
        short = s.session._shorter()
        assert "Dark mode is on" in short.messages[-1].text
        assert "pending" in short.messages[-1].text

    play(scene, ['mode do\nplan "Dark mode is on | Text size is larger"\nwait'])
