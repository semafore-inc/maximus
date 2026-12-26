"""Cells of a table often have the same name and get the same value. Each is a step of its own."""

import pytest
from stage import play


def fill(values, key, *, then="done", name="Cell"):
    lines = "\n".join(f'type field "{name}" "{value}"\nkey {key}' for value in values)

    async def scene(s):
        await s.say("fill in the row please")

    return play(scene, [f"{lines}\ndone"], then=then, seconds=10)


def typed(s):
    return [a["text"] for a in s.actions if a["kind"] == "type"]


@pytest.mark.parametrize("key", ["tab", "down", "right"])
@pytest.mark.parametrize(
    "values",
    [["10", "0", "100", "0"], ["0", "0", "0", "0"], ["1", "2", "1", "2"], ["Yes", "No", "Yes"], ["7", "7"]],
)
def test_the_same_value_in_several_cells(values, key):
    s = fill(values, key)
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
