"""A table in one text: the device refuses a tab that leaves the field, so it goes in cell by cell."""

import asyncio

import pytest
from thin_stage import Stage, play, typed

from maximus_server import messages as m
from maximus_server.controls import Control
from maximus_server.thin.cells import MOST_STEPS, in_cells

A1 = Control("A1", "cell", 210, 300)
CLICK = 'click 210 300 cell "A1"'
ROW = 'type "Tree\\tHeight\\tAge"'
TABLE = 'type "Tree\\tHeight\\nOak\\t+12%\\nElm\\t9"'
IN_CELLS = [
    "type Tree", "tab", "type Height", "enter", "type Oak", "tab", "type +12%", "enter", "type Elm", "tab", "type 9",
]  # fmt: skip


class Sheet(Stage):
    """Refuses each text with a tab in it, as the app does in a table on a web page."""

    refuses = "tab_leaves_the_field"

    def _answer(self, data):
        if data["kind"] == "type" and "\t" in data["text"]:
            self.finish(data["id"], "refused", picture=False, reason=self.refuses)
        else:
            super()._answer(data)


def sheet(answers, **more):
    more = {"untargeted": True, "stage": Sheet, "controls": [A1], "seconds": 30, **more}
    return play(more.pop("scene", typed("put the trees into the table")), answers, **more)


def after_the_refusal(s):
    at = next(n for n, one in enumerate(s.actions) if one["kind"] == "type" and "\t" in one["text"])
    return s.did[at + 1 :]


@pytest.mark.parametrize(
    "line", [TABLE, TABLE.replace("\\t", "\t"), TABLE.replace("\\t", "\t").replace("\\n", "\n")]
)
def test_a_table_goes_in_cell_by_cell(line):
    """Real models write tabs and line breaks as they are, or spelled out, from one answer to the next."""
    s = sheet([f"mode do\n{CLICK}\n{line}", "done"])
    assert after_the_refusal(s) == IN_CELLS
    assert s.end == "done"


def test_the_steps_behind_a_table_still_go_out():
    s = sheet([f"mode do\n{CLICK}\n{ROW}\nkey enter", "done"])
    assert after_the_refusal(s) == ["type Tree", "tab", "type Height", "tab", "type Age", "enter"]


def test_an_empty_cell_is_only_passed():
    s = sheet([f'mode do\n{CLICK}\ntype "Oak\\t\\t9"', "done"])
    assert after_the_refusal(s) == ["type Oak", "tab", "tab", "type 9"]


def test_where_a_tab_stays_in_the_text_it_goes_in_as_it_is():
    s = sheet([f"mode do\n{CLICK}\n{TABLE}", "done"], stage=Stage)
    assert [a["text"] for a in s.actions if a["kind"] == "type"] == ["Tree\tHeight\nOak\t+12%\nElm\t9"]


def test_another_refusal_is_not_gone_around():
    class Secret(Sheet):
        refuses = "secure_field"

    s = sheet([f"mode do\n{CLICK}\n{TABLE}", 'fail "It is not allowed."'], stage=Secret)
    assert after_the_refusal(s) == []


def test_a_cell_that_is_refused_ends_the_table():
    s = sheet(
        [f"mode do\n{CLICK}\n{TABLE}", 'fail "It does not work."'],
        reacts=True,
        statuses={"tab": "refused own_controls"},
    )
    assert after_the_refusal(s) == ["type Tree", "tab"]


def test_a_row_that_does_not_show_ends_the_table():
    s = sheet(
        [f"mode do\n{CLICK}\n{TABLE}", 'fail "It does not work."'],
        reacts=lambda data: data["kind"] == "click",
    )
    assert after_the_refusal(s) == ["type Tree", "tab", "type Height", "enter"]


def test_new_words_end_the_table():
    async def scene(s):
        s.type("put the trees into the table")
        while "type Oak" not in s.did:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        s.type("no, stop that and close the page")

    s = sheet([f"mode do\n{CLICK}\n{TABLE}"], scene=scene, then="wait")
    assert "type Elm" not in s.did


def test_stop_ends_the_table():
    async def scene(s):
        s.type("put the trees into the table")
        while "type Oak" not in s.did:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        s.stop()

    s = sheet([f"mode do\n{CLICK}\n{TABLE}"], scene=scene, then="wait")
    assert "type Elm" not in s.did


def test_without_a_text_that_needs_no_field_the_model_is_told_how():
    s = sheet([f"mode do\n{CLICK}\n{TABLE}", "done"], untargeted=False)
    assert after_the_refusal(s) == []
    assert "cell by cell" in s.question(1)


def test_a_table_without_its_end_is_not_typed():
    s = sheet([f'mode do\n{CLICK}\ntype "Tree\tHeight\nOak\t12', "done"])
    assert not [a for a in s.actions if a["kind"] == "type"]


def test_a_text_of_several_lines_without_tabs_is_refused_as_before():
    """The empty lines in it are lost on the way, so it would not be what the model wrote."""
    s = sheet([f'mode do\n{CLICK}\ntype "Dear Kim,\n\nI am late."', "done"])
    assert not [a for a in s.actions if a["kind"] == "type"]


def test_a_huge_table_is_left_to_the_model():
    step = m.Action("type", text="\n".join(["a\tb"] * MOST_STEPS))
    assert in_cells(step) == ()


def test_the_first_cell_keeps_its_field():
    field = m.Target("A1", "cell")
    first, *rest = in_cells(m.Action("type", text="a\tb", target=field))
    assert first == m.Action("type", text="a", target=field)
    assert [one.target for one in rest] == [None, None]


def test_empty_cells_and_rows_of_a_text_with_real_line_breaks_stay_where_they_are():
    table = 'type "Item\tJan\tFeb\n\tUSD\tUSD\n\nRent\t1\t2"'
    s = sheet([f"mode do\n{CLICK}\n{table}", "done"], stage=Stage)
    assert [a["text"] for a in s.actions if a["kind"] == "type"] == [
        "Item\tJan\tFeb\n\tUSD\tUSD\n\nRent\t1\t2"
    ]


def test_empty_rows_at_the_top_are_passed_and_those_at_the_end_left_out():
    steps = in_cells(m.Action("type", text="\n\nA\tB\n\n"))
    assert [one.text or "+".join(one.keys) for one in steps] == ["enter", "enter", "A", "tab", "B"]


def test_blank_lines_and_spaces_between_other_lines_change_nothing():
    s = sheet([f"\n  mode do\r\n\n  {CLICK}\r\n\n", "done"])
    assert s.did == ["A1"]
