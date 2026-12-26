"""The prompt holds general rules. What it teaches is measured with ``bench``, not here."""

import re

import pytest

from maximus_server.lines import parse_line
from maximus_server.prompt import ACTION_PROMPT

APPS = "whatsapp|telegram|slack|finder|safari|chrome|gmail|outlook|spotlight|excel|the dock"
EXAMPLES = [
    line
    for line in ACTION_PROMPT.split("\nExample.", 1)[1].splitlines()[1:]
    if not line.startswith("Example.")
]


def test_it_names_no_app():
    """A rule for one app would help there and mislead elsewhere."""
    assert not re.search(APPS, ACTION_PROMPT, re.IGNORECASE)


def test_its_rules_are_for_every_kind_of_task():
    """Messages are one case of many. A rule about them alone says nothing for a form, a file or a payment."""
    rules = ACTION_PROMPT.split("\nRules:\n")[1].split("\nExample.")[0]
    assert not re.search(r"\b(messages?|e?mails?|chats?|posts?)\b", rules, re.IGNORECASE)


def test_it_stays_short():
    """Every question carries it. This is about 1,500 tokens."""
    assert len(ACTION_PROMPT) < 6300


def test_its_rules_are_numbered_without_a_gap():
    numbers = [int(n) for n in re.findall(r"^(\d+)\. ", ACTION_PROMPT, re.MULTILINE)]
    assert numbers == list(range(1, len(numbers) + 1))


@pytest.mark.parametrize("line", EXAMPLES)
def test_its_examples_are_in_the_format(line):
    parse_line(line)


def test_a_mark_carries_the_name_of_its_control():
    """The app finds the real control by it. The example marks the button that the next one clicks."""
    marks = [parse_line(line) for line in EXAMPLES if line.startswith("highlight")]
    clicked = [line for line in EXAMPLES if line.startswith("click")]
    assert marks
    assert all(any(f'"{mark.action.text}"' in line for line in clicked) for mark in marks)
