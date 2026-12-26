"""Which check of the device turned a step back. The model hears what is there, and the log nothing that is on the screen."""

import asyncio
import logging

import pytest
from stage import play
from test_stuck import notes

from maximus_server import messages as m
from maximus_server.trying import role_only

BODY = {"v": 1, "epoch": 1, "id": "a", "status": "stale", "reason": "target_changed"}
EDIT = 'click 300 700 field "Message to Priya"\n'


def test_the_check_is_read_from_a_result():
    assert m.parse_result({**BODY, "check": "kind"}).check == "kind"
    assert m.parse_result(BODY).check is None


@pytest.mark.parametrize("odd", ["", 7, ["kind"], "Hi Priya", "kind\n", "k" * 40, "é"])
def test_an_odd_check_is_left_out(odd):
    assert m.parse_result({**BODY, "check": odd}).check is None


def turned_back(there, check="kind"):
    async def scene(s):
        s.obey = False
        s.type("write to Priya")
        await asyncio.sleep(0.3)
        name = s.actions[-1]["id"]
        s.out.pop(name)
        s.session.result(
            m.Result(s.session.epoch, name, "stale", s.shown, "target_changed", there, check=check)
        )
        s.show()
        await asyncio.sleep(1)

    return play(scene, [EDIT], then="done")


def test_the_model_hears_the_kind_of_a_control_without_a_name():
    told = notes(turned_back(m.Target("", "group")))
    assert 'There is no control with a name there, only one with the role "group"' in told
    assert 'is called "Voice", and its role is "button"' in notes(
        turned_back(m.Target("Voice", "button"), "name")
    )


def test_the_log_says_which_check_it_was_and_nothing_from_the_screen(caplog):
    with caplog.at_level(logging.INFO, "maximus.steps"):
        turned_back(m.Target("Secret garden", "button"), "name")
        turned_back(m.Target("", "group"), None)
    lines = [r.getMessage() for r in caplog.records if "turned back" in r.getMessage()]
    assert lines[0] == "a1 was turned back: click on a field, there is a button, check name"
    assert lines[1] == "a1 was turned back: click on a field, there is a group, check unknown"
    assert not any(word in caplog.text for word in ("Secret garden", "Priya"))


@pytest.mark.parametrize("odd", ["", "See you at six", "x" * 30, "6 pm", "a\nb"])
def test_a_role_that_could_be_something_else_is_not_logged(odd):
    assert role_only(m.Target("Priya", odd)) == role_only(None) == "thing"
    assert role_only(m.Target("Priya", "text field")) == "text field"
