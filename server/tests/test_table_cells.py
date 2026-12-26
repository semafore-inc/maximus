"""Cells of a table often have the same name and get the same value. Each is a step of its own."""

import pytest
from stage import play


def fill(values, key, *, name="Cell", role="field"):
    lines = "\n".join(f'type {role} "{name}" "{value}"\nkey {key}' for value in values)

    async def scene(s):
        await s.say("fill in the row please")

    return play(scene, [f"{lines}\ndone"], then="done", seconds=10)


def typed(s):
    return [a["text"] for a in s.actions if a["kind"] == "type"]


@pytest.mark.parametrize(
    ("role", "key"),
    [("field", "tab"), ("field", "shift+tab"), ("cell", "tab"), ("cell", "down"), ("cell", "right")],
)
@pytest.mark.parametrize(
    "values",
    [["10", "0", "100", "0"], ["0", "0", "0", "0"], ["1", "2", "1", "2"], ["Yes", "No", "Yes"], ["7", "7"]],
)
def test_the_same_value_in_several_cells(values, role, key):
    s = fill(values, key, role=role)
    assert typed(s) == values
    assert len(s.actions) == 2 * len(values)
    assert len(s.model.asked) == 1


def test_the_same_text_twice_without_moving_on_goes_out_once():
    async def scene(s):
        await s.say("write it")

    s = play(scene, ['type field "Name" "Lee"\ntype field "Name" "Lee"'], then="done", seconds=10)
    assert typed(s) == ["Lee"]


def test_the_same_message_twice_goes_out_once():
    """Return may send, so nobody can tell it from a slip of the model. A look comes first."""
    s = fill(["On my way", "On my way"], "enter", name="Message")
    assert typed(s) == ["On my way"]


@pytest.mark.parametrize("role", ["field", "cell"])
@pytest.mark.parametrize(
    "key", ["home", "end", "pageup", "pagedown", "cmd+right", "right", "down", "left", "up"]
)
def test_a_key_that_stays_in_the_field_does_not_make_it_another_text(role, key):
    """In a field, an arrow key only moves the caret. In a table, it goes to the next cell."""
    s = fill(["hello", "hello"], key, name="Message", role=role)
    leaves = role == "cell" and key in ("right", "down", "left", "up")
    assert typed(s) == ["hello"] * (1 + leaves)
