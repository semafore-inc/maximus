# mypy: ignore-errors
import re

import pytest

from bench.more_cases import FULL
from bench.strict import ANSWER, CHECKED, IN_PIXELS, StrictPixels, StrictVllm
from maximus_server.checker import _read
from maximus_server.conversation import Conversation
from maximus_server.lines import parse_line
from maximus_server.prompt import ACTION_PROMPT, CHECK_PROMPT

GOOD = [
    'click 500 300 button "Bar"', "wait", 'done "It is a \\"bar\\" chart."', "key cmd+shift+s", "key enter",
    'type field "Message" "Bis Freitag, 10 Uhr."', "scroll 500 500 0 -300", 'point 1000 0 "Hier"',
    'highlight 1 2 3 4', 'arrow 1 2 3 4 "x"', 'note "a"', "ignore", "clear", 'ask "Which one?"',
]  # fmt: skip


@pytest.mark.parametrize("line", GOOD)
def test_what_the_pattern_allows_can_be_read(line):
    assert re.fullmatch(ANSWER, line)
    assert re.fullmatch(ANSWER, f"{line}\nwait\n")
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
    assert not re.fullmatch(ANSWER, line)


def test_every_known_answer_is_allowed():
    for case in FULL:
        for move in case.moves:
            if "@" not in move.line:
                assert re.fullmatch(ANSWER, move.line), move.line


def test_steps_and_checks_are_held_to_their_own_format():
    model = StrictVllm("m", "http://127.0.0.1:9/v1")
    steps = Conversation().add("system", ACTION_PROMPT).add("user", "x")
    check = Conversation().add("system", CHECK_PROMPT).add("user", "x")
    assert model._body(steps, 9, True)["structured_outputs"] == {"regex": ANSWER}
    assert model._body(check, 9, True)["structured_outputs"] == {"regex": CHECKED}


@pytest.mark.parametrize("line", ["yes goal", "unsure a1", "no a12", 'no goal "it is \\"red\\""'])
def test_what_the_checker_may_write_can_be_read(line):
    assert re.fullmatch(CHECKED, f"{line}\nyes goal")
    assert _read(line) is not None


@pytest.mark.parametrize("line", ['yes goal "it shows"', "goal: yes", "Yes", ""])
def test_what_the_checker_cannot_read_is_not_allowed(line):
    assert not re.fullmatch(CHECKED, line)


def test_pixels_may_be_larger():
    assert re.fullmatch(IN_PIXELS, 'click 1279 799 button "Bar"')
    talk = Conversation().add("system", ACTION_PROMPT).add("user", "x")
    body = StrictPixels("m", "http://127.0.0.1:9/v1")._body(talk, 9, True)
    assert body["structured_outputs"] == {"regex": IN_PIXELS}
