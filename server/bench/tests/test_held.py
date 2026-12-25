# mypy: ignore-errors
import re

import pytest

from bench.more_cases import FULL
from maximus_server.lines import parse_line
from maximus_server.models.held import IN_PIXELS, IN_THOUSANDTHS

GOOD = [
    'click 500 300 button "Bar"', "wait", 'wait "the page"', 'done "It is a \\"bar\\" chart."', "key cmd+shift+s", "key enter",
    'type field "Message" "Bis Freitag, 10 Uhr."', "scroll 500 500 0 -300", 'point 1000 0 "Hier"',
    'highlight 1 2 3 4', 'arrow 1 2 3 4 "x"', 'note "a"', "ignore", "clear", 'ask "Which one?"',
]  # fmt: skip


@pytest.mark.parametrize("line", GOOD)
def test_what_the_pattern_allows_can_be_read(line):
    assert re.fullmatch(IN_THOUSANDTHS, line)
    assert re.fullmatch(IN_THOUSANDTHS, f"{line}\nwait\n")
    parse_line(line)


@pytest.mark.parametrize(
    "line",
    [
        "Sure, I will",
        "click 5 5 button Bar",
        'click 1001 5 button "Bar"',
        'click 5.5 5 button "Bar"',
        "key command+s",
        "",
        'say "a',
    ],
)
def test_what_cannot_be_read_is_not_allowed(line):
    assert not re.fullmatch(IN_THOUSANDTHS, line)


def test_every_known_answer_is_allowed():
    for case in FULL:
        for move in case.moves:
            if "@" not in move.line:
                assert re.fullmatch(IN_THOUSANDTHS, move.line), move.line


def test_pixels_may_be_larger():
    assert re.fullmatch(IN_PIXELS, 'click 1279 799 button "Bar"')
