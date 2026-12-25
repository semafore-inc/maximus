# mypy: ignore-errors
"""The made-up apps do what a Mac does."""

import pytest

from bench.more_cases import _WROTE, _unchanged
from bench.world import FILES, FILES_START, MAIL, perform
from maximus_server.lines import parse_line


def after(app, state, *lines):
    for line in lines:
        state, _ = perform(app, state, parse_line(line).action)
    return state


NAMING = {**FILES_START, "chosen": "Holiday photos", "naming": True, "typed": "Beach photos"}


@pytest.mark.parametrize(
    "keys", [("key cmd+a",), ("key cmd+a", "key backspace"), ("key cmd+a", "key delete")]
)
def test_what_is_typed_after_selecting_everything_replaces_it(keys):
    assert after(FILES, NAMING, *keys, 'type field "New name" "Beach trip"')["typed"] == "Beach trip"


def test_without_selecting_it_is_added():
    assert after(FILES, NAMING, 'type field "New name" " two"')["typed"] == "Beach photos two"


def test_selecting_alone_changes_nothing_and_lasts_for_one_step():
    assert _unchanged(_WROTE)(after(MAIL, _WROTE, "key cmd+a"))
    typed = after(MAIL, _WROTE, "key cmd+a", "key esc", 'type field "Message" "!"')
    assert typed["body"] == _WROTE["body"] + "!"
