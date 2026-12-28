"""A ``type`` line that the model wrote like a click is read as what it means."""

import pytest

from maximus_server.lines import parse_line
from maximus_server.mending import mended
from maximus_server.messages import Target

FIELD = Target("Search", "field")


def test_a_place_before_the_field_is_left_out() -> None:
    line = mended('type 700 172 field "Search" "google earnings call"', None)
    assert line == 'type field "Search" "google earnings call"'
    action = parse_line(line).action
    assert action is not None
    assert (action.kind, action.text, action.target) == ("type", "google earnings call", FIELD)


def test_a_place_alone_means_the_field_that_was_clicked_last() -> None:
    line = mended('type 700 465 "Kim \\"K\\" Lee"', FIELD)
    assert line == 'type field "Search" "Kim \\"K\\" Lee"'
    action = parse_line(line).action
    assert action is not None
    assert (action.text, action.target) == ('Kim "K" Lee', FIELD)


def test_a_text_alone_means_the_field_that_was_clicked_last() -> None:
    assert mended('type "https://sheets.new"', FIELD) == 'type field "Search" "https://sheets.new"'
    assert mended('type "x"', None) == 'type "x"'


def test_a_place_alone_stays_wrong_when_nothing_was_clicked() -> None:
    raw = 'type 700 465 "Kim"'
    assert mended(raw, None) == raw


def test_a_name_with_quotes_is_written_as_one_text() -> None:
    line = mended('type 1 2 "x"', Target('The "big" box', "field"))
    assert parse_line(line).action.target == Target('The "big" box', "field")


@pytest.mark.parametrize(
    "raw",
    [
        'type field "Search" "words"',
        'click 700 172 field "Search"',
        'type 700 172 field "Search"',
        'type 700 "Search" "words"',
        'type 700 172 FIELD "Search" "words"',
        'say "type 1 2 \\"x\\""',
        "wait",
        "",
    ],
)
def test_every_other_line_stays_as_it_is(raw: str) -> None:
    assert mended(raw, FIELD) == raw


def _kinds(caplog) -> list[str]:
    import re

    found = (re.match(r"an answer \(([a-z ]+)\)", r.getMessage()) for r in caplog.records)
    return [one[1] for one in found if one]


@pytest.mark.parametrize("line", ['type 500 300 field "Bar" "hello"', 'type 500 300 "hello"'])
def test_in_a_request_such_a_line_becomes_a_step(caplog, line: str) -> None:
    import logging

    from stage import play

    async def ask(s) -> None:
        await s.say("click bar and type hello")

    caplog.set_level(logging.INFO, logger="maximus.answers")
    play(ask, ['click 500 300 field "Bar"', line], then="done")
    assert _kinds(caplog)[:2] == ["step", "step"]
