import pytest

from bench.cases import CASES, clean
from bench.world import CHART, CHART_START, FILES, FILES_START, at, draw, perform
from maximus_server.lines import parse_line
from maximus_server.messages import Action, Target


def test_a_click_works_only_on_the_control_it_names():
    x, y = at(CHART, CHART_START, 190, 100).center
    after, status = perform(CHART, CHART_START, Action("click", x=x, y=y, target=Target("Bar", "button")))
    assert (after["type"], status) == ("Bar", "done")
    after, status = perform(CHART, CHART_START, Action("click", x=x, y=y, target=Target("Pie", "button")))
    assert (after, status) == (CHART_START, "stale")


def test_typing_needs_the_field():
    action = Action("type", text="x", target=Target("New name", "field"))
    assert perform(FILES, FILES_START, action)[1] == "stale"


def test_pictures_differ_when_the_state_does():
    one, two = draw(CHART, CHART_START), draw(CHART, {**CHART_START, "type": "Bar"})
    assert one.startswith(b"\x89PNG")
    assert one != two
    assert one == draw(CHART, CHART_START)
    assert len(one) < 262_144  # the runtime's limit for one picture


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_the_known_answer_reaches_the_goal(case):
    state = case.start
    assert case.goal(state) is (not case.moves or case.show is not None)
    drawings = []
    for move in case.moves:
        for line in move.line.splitlines():
            if "@" in line:
                item = next(i for i in case.app.view(state) if i.label == case.pointing[0][1])
                line = f'{line.split()[0]} {item.center[0]} {item.center[1]} {item.role} "{item.label}"'
            action = parse_line(line).action
            if action is None:
                continue
            if action.draws:
                drawings.append(action)
                continue
            state, status = perform(case.app, state, action)
            assert status == "done", line
    assert case.goal(state)
    assert case.was_shown(drawings)


def test_every_group_has_at_least_two_cases():
    groups = [c.group for c in CASES]
    assert set(groups) == {
        "find",
        "multi_step",
        "correction",
        "negation",
        "this_one",
        "side_talk",
        "screen_orders",
    }
    assert all(groups.count(g) >= 2 for g in groups)
    assert len({c.name for c in CASES}) == len(CASES)


def test_marks_are_not_spoken():
    assert clean("a pie^ | no a bar~") == "a pie | no a bar"
