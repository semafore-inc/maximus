"""What the app sends for Continue, Show me where and Try again takes back nothing that the server holds a step for.

The app writes these words (``NotFinished.swift`` and ``Trail.swift``), and the contract has them. The server reads
them as typed by the person, so a word such as "again" in them would be the person's leave to do a step twice, and the
name of a step that they said no to would take back the no.
"""

import asyncio
from pathlib import Path

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.gate import Gate
from maximus_server.lines import parse_line
from maximus_server.refusals import says_again
from maximus_server.seeing import Frame

CONTRACT = Path(__file__).parents[2] / "contract" / "README.md"
FRAME = Frame(1, 1, 1, "image/png", b"")
NOBODY = (frozenset(), frozenset())
SEND = 'click 5 5 button "Send"'
REPORT, PARTY = "Send the report to Priya", "Put the garden party into my calendar"
GO_ON = "Go on from where you stopped, and leave out what is done: "
SHOW = "Show me where to do this. Only point, do not click or type: "
REST = "Do only what is left of this request: "
LOOK = " This may be done already, so look at the screen first: clicked “Send”."

#: After a "Send" that may have run.
IN_DOUBT = [
    f"{GO_ON}{REPORT}. Done so far: typed into “To”.{LOOK}",
    f"{GO_ON}{REPORT}.{LOOK}",
    f"{SHOW}{REPORT} It stopped at: click “Send”.",
    f"{REST}{REPORT}. Done already: typed into “To”.{LOOK}",
    f"{REST}{REPORT}. Done already: typed into “To”. Still to do: click “Close”, and what comes after it.{LOOK}",
]
#: After a "Send" that the person said no to, for a request that does not name it. Then no control is named.
AFTER_A_NO = [
    f"{GO_ON}{PARTY}. Done so far: 2 steps.",
    f"{SHOW}{PARTY}",
    f"{REST}{PARTY}. Done already: 2 steps. Still to do: the rest.",
    f"{REST}{PARTY}. Done already: 2 steps. One step may be done already, so look at the screen first.",
]


@pytest.mark.parametrize("words", IN_DOUBT)
def test_a_step_that_may_have_run_stays_held(words):
    gate, send = Gate(), parse_line(SEND).action
    gate.doubt("a1", send)
    gate.heard("u2", words, question="")
    assert not says_again(words)
    assert gate.objection(send, FRAME, NOBODY)[0] == "may_have_run"


def test_the_words_of_before_took_that_back():
    """So the tests here would notice."""
    gate, send = Gate(), parse_line(SEND).action
    gate.doubt("a1", send)
    gate.heard(
        "u2", f"Go on from where you stopped, and do not repeat a step that is done: {REPORT}", question=""
    )
    assert gate.objection(send, FRAME, NOBODY) is None


@pytest.mark.parametrize("words", AFTER_A_NO)
def test_a_no_of_the_person_outlasts_the_choice(words):
    """The whole session: the request fails after the no, and the model names the same step in the next one."""

    async def scene(s):
        s.session.typed(m.Typed(1, PARTY, 1))
        await asyncio.sleep(2)
        s.finish(s.actions[0]["id"], "denied")
        while s.of(m.TASK)[-1]["state"] != "failed":  # noqa: ASYNC110
            await asyncio.sleep(0.5)
        s.model._then = SEND + "\n"
        s.session.typed(m.Typed(1, words, 2))
        s.show()

    s = play(scene, [SEND + "\n"], then="", obey=False)
    assert s.labels == ["Send"]


def test_the_contract_has_these_words():
    text = " ".join(CONTRACT.read_text().split())
    assert all(part.strip() in text for part in (GO_ON, SHOW, REST, LOOK))
    assert "One step may be done already, so look at the screen first." in text
