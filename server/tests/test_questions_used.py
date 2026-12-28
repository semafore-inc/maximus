"""The log says for each request how many questions were asked and how many answers were used, without a word."""

import asyncio
import logging
import re

import pytest
from hosted_stage import TALK, hosted
from stage import play

from maximus_server.answers import USED, used_of
from maximus_server.testing.service import MadeUpService, Says
from maximus_server.testing.virtual import run_virtual

BAR = 'click 500 300 button "Bar"'
LINE = re.compile(
    r"^a request \((?P<how>[a-z_ ]+)\) asked (?P<asked>\d+) questions, (?P<used>\d+) used; (?P<rest>.+)$"
)


@pytest.fixture
def requests(caplog):
    caplog.set_level(logging.INFO, logger="maximus.answers")

    def lines():
        found = [LINE.match(r.getMessage()) for r in caplog.records]
        return [one.groupdict() for one in found if one]

    return lines


async def ask(s):
    await s.say("click bar")


def test_a_request_says_how_many_answers_were_used(requests):
    play(ask, [BAR, "wait", 'done "Clicked."'], seconds=8)
    (line,) = requests()
    assert (line["how"], line["asked"], line["used"]) == ("done", "3", "2")
    assert line["rest"] == "not used: 1 wait"


def test_a_request_without_waste_says_so(requests):
    play(ask, [BAR, 'done "Clicked."'], seconds=8)
    (line,) = requests()
    assert (line["asked"], line["used"], line["rest"]) == ("2", "2", "not used: none")


def test_the_next_request_counts_from_nothing(requests):
    async def scene(s):
        await s.say("click bar")
        await asyncio.sleep(4)
        await s.say("click bar again", utterance="u2")

    play(scene, [BAR, 'done "Clicked."', "wait", BAR, 'done "Again."'], seconds=8)
    first, second = requests()
    assert (first["asked"], first["used"]) == ("2", "2")
    assert int(second["asked"]) == int(second["used"]) + 1


def test_what_counts_as_used():
    assert used_of(("step", "not sent", "wait", "done", "broken off", "wait")) == (
        2,
        "1 broken off, 1 not sent, 2 wait",
    )
    assert {"step", "done", "ask", "shown", "fail", "change", "note", "not for us"} <= USED
    assert not {"wait", "not sent", "broken off", "not readable", "nothing"} & USED


def test_an_answer_that_nobody_waited_for_is_not_called_empty(caplog):
    """The session has left before the first word. The text came, so nothing is wrong with the model."""
    caplog.set_level(logging.INFO, logger="maximus.hosted")
    service = MadeUpService([Says('click 1 1 button "Bar"', first=0.5)])

    async def main():
        pieces = hosted(service).stream(TALK, max_tokens=100)
        first = asyncio.create_task(anext(pieces))
        await asyncio.sleep(0.1)
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        await pieces.aclose()
        await asyncio.sleep(3)

    run_virtual(main())
    assert "an answer without text" not in caplog.text
    assert "an answer that nobody waited for" in caplog.text
    assert "Bar" not in caplog.text
