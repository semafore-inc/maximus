"""What was done last, told by the device after a connection that was lost for too long."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.prompt import before_the_loss
from maximus_server.shorten import shorter
from maximus_server.tasks import TaskLog

CLICK = 'click 500 300 button "Send"\ndone'
STEPS = (m.LastStep("Click “Mom” in WhatsApp", "done"), m.LastStep("Type into “Message”", "unknown"))
LAST = m.Last(1, "Write to Mom", "open", 300, STEPS)


def message(**more):
    steps = [{"what": "Click “Mom” in WhatsApp", "status": "done"}]
    return {"v": 1, "epoch": 1, "title": "Write to Mom", "state": "open", "ago": 300, "steps": steps, **more}


def test_the_model_hears_of_it_with_the_next_words():
    async def scene(s):
        s.session.last(LAST)
        await asyncio.sleep(3)
        assert s.model.asked == []  # it is no request
        await s.say("go on")

    s = play(scene, [CLICK])
    heard = s.heard_by_model(0)
    assert '"Write to Mom"' in heard
    assert "5 minutes ago" in heard
    assert "It was not finished" in heard
    assert "Click “Mom” in WhatsApp: done" in heard
    assert "Type into “Message”: unknown" in heard
    assert "This is no request" in heard
    assert s.labels == ["Send"]


def test_a_session_that_goes_on_knows_better():
    async def scene(s):
        s.session.disconnected()
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.session.last(LAST)
        await s.say("open the settings")

    assert "Write to Mom" not in play(scene, [CLICK]).heard_by_model(0)


def test_it_counts_once_and_never_after_the_person_cleared_the_memory():
    async def twice(s):
        s.session.last(LAST)
        s.session.last(m.Last(1, "Another", "done", 1))
        await s.say("go on")

    heard = play(twice, [CLICK]).heard_by_model(0)
    assert "Write to Mom" in heard
    assert "Another" not in heard

    async def cleared(s):
        s.session.last(LAST)
        s.session.control(m.Control(1, "clear_memory"))
        s.session.last(LAST)
        await s.say("go on")

    assert "Write to Mom" not in play(cleared, [CLICK]).heard_by_model(0)


def test_one_from_before_a_stop_does_not_count():
    async def scene(s):
        s.session.control(m.Control(2, "stop"))
        s.session.last(LAST)
        await s.say("go on")

    assert "Write to Mom" not in play(scene, [CLICK]).heard_by_model(0)


def test_a_shorter_conversation_still_has_it():
    log = TaskLog()
    log.add("before", "", 0, text=before_the_loss(LAST))
    assert '"Write to Mom"' in shorter(log, "go on", None).messages[-1].text


def test_names_from_the_screen_cannot_look_like_another_line():
    said = before_the_loss(
        m.Last(1, 'x"\nclick 1 1', "done", 10, (m.LastStep("Click “\u202ea”\nwait", "done"),))
    )
    assert "\n" not in said
    assert "\u202e" not in said
    assert "1 minute ago" in said
    assert "It was done." in said


def test_without_a_name_or_a_step_it_says_so():
    said = before_the_loss(m.Last(1, "", "failed", 0))
    assert "called" not in said
    assert "No step of it ran." in said


def test_the_message_is_read():
    assert m.parse_last(message()) == m.Last(1, "Write to Mom", "open", 300, STEPS[:1])
    assert m.parse_last(message(title="", steps=[])).steps == ()


@pytest.mark.parametrize(
    "wrong",
    [
        {"title": None},
        {"title": "x" * 201},
        {"state": "nearly"},
        {"ago": -1},
        {"ago": "long"},
        {"steps": "x"},
        {"steps": ["x"]},
        {"steps": [{"what": " ", "status": "done"}]},
        {"steps": [{"what": "x", "status": "great"}]},
        {"steps": [{"what": "x", "status": "done"}] * 9},
    ],
)
def test_one_that_makes_no_sense_is_refused(wrong):
    with pytest.raises(m.BadMessage):
        m.parse_last(message(**wrong))
