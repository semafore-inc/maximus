"""Which check of the device turned a step back is in the log, and nothing that is on the screen."""

import asyncio
import logging

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.turned_back import ROLES

BODY = {"v": 1, "epoch": 1, "id": "a", "status": "stale", "reason": "target_changed"}


@pytest.mark.parametrize("check", ["kind", "name", "beside", "no_text", "question"])
def test_the_check_is_read_from_a_result(check):
    assert m.parse_result({**BODY, "check": check}).check == check
    assert m.parse_result(BODY).check is None


@pytest.mark.parametrize("odd", ["", 7, ["kind"], {"a": 1}, "priya", "kind\n", "Kind"])
def test_any_other_check_is_left_out(odd):
    assert m.parse_result({**BODY, "check": odd}).check is None


def line_of(caplog, there, check, role="field", status="stale", reason="target_changed"):
    async def scene(s):
        s.obey = False
        s.type("write to Priya")
        await asyncio.sleep(0.3)
        name = s.actions[-1]["id"]
        s.out.pop(name)
        s.session.result(m.Result(s.session.epoch, name, status, s.shown, reason, there, check=check))
        s.show()
        await asyncio.sleep(1)

    caplog.clear()
    with caplog.at_level(logging.DEBUG, "maximus.steps"):
        play(scene, [f'click 300 700 {role} "Message to Priya"\n'], then="done")
    assert "Priya" not in caplog.text
    assert "garden" not in caplog.text
    return [r.getMessage() for r in caplog.records if "turned back" in r.getMessage()]


def test_the_log_has_the_check_and_both_roles(caplog):
    named = line_of(caplog, m.Target("Secret garden", "button"), "name")
    assert named == ["a1 was turned back: click, meant: field, there: button, has a name: yes, check: name"]
    bare = line_of(caplog, m.Target("", "group"), "kind")
    assert bare == ["a1 was turned back: click, meant: field, there: group, has a name: no, check: kind"]
    old = line_of(caplog, None, None)
    assert old == [
        "a1 was turned back: click, meant: field, there: nothing, has a name: unknown, check: unknown"
    ]


def test_a_word_that_is_no_role_stays_out_of_the_log(caplog):
    line = line_of(caplog, m.Target("", "Priya garden"), "kind", role="priya")
    assert line == [
        "a1 was turned back: click, meant: another role, there: another role, has a name: no, check: kind"
    ]


def test_other_ends_of_a_step_write_no_such_line(caplog):
    assert not line_of(caplog, m.Target("Message to Priya", "field"), None, status="done", reason=None)
    assert not line_of(caplog, None, None, reason="other_app")


def test_the_roles_are_plain_lower_case_words():
    assert all(role == role.lower().strip() and role.replace(" ", "").isalpha() for role in ROLES)
