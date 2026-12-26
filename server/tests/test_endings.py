"""``done`` counts only for what really ran, and no request stays open for ever."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

BAR = 'click 500 300 button "Bar"\n'
BLUE = 'click 5 700 button "Blue"\n'
SEND = 'click 5 5 button "Send"\n'


def states(stage):
    return [t["state"] for t in stage.of(m.TASK)]


def test_done_is_dropped_when_a_newer_step_was_sent_during_the_check():
    async def scene(s):
        s.check_model._first = 1.5
        base = s.on_event

        def device(topic, data):
            s.obey = not (topic == m.ACTION and data["target"]["label"] == "Blue")
            base(topic, data)

        s.runtime._listener = device
        await s.say("make it a bar chart", "make it a bar chart", gap=0.3)

    s = play(scene, [BAR + "done", BLUE], then="wait", first=0.5, seconds=20)
    assert s.labels == ["Bar", "Blue"]
    assert "done" not in states(s)


def test_done_is_dropped_when_the_model_asks_something_after_all():
    async def scene(s):
        s.check_model._first = 1.5
        await s.say("make it a bar chart", "make it a bar chart", gap=0.3)

    s = play(scene, [BAR + "done", 'ask "Which colour?"'], then="wait", first=0.5, seconds=20)
    assert states(s)[-1] == "asking"
    assert "done" not in states(s)


def test_steps_that_waited_still_count_for_their_done():
    async def scene(s):
        await s.say("send it to Bob", final=False, gap=1.0)
        await s.say("send it to Bob")

    s = play(scene, [SEND + 'done "Sent."'], then="wait", seconds=20)
    assert s.labels == ["Send"]
    assert states(s)[-1] == "done"


def test_a_step_that_a_takeover_dropped_cancels_its_done():
    async def scene(s):
        await s.say("send it to Bob and make it nice", final=False, gap=1.0)
        s.session.control(m.Control(1, "takeover", None))
        await asyncio.sleep(0.5)
        await s.say("send it to Bob and make it nice")
        s.session.control(m.Control(1, "resume", None))

    s = play(scene, [SEND + 'done "Sent."'], then="wait", seconds=30)
    assert "done" not in states(s)
    assert "Sent." not in s.said


def test_a_step_that_a_lost_connection_dropped_cancels_its_done():
    async def scene(s):
        await s.say("send it to Bob and make it nice", final=False, gap=1.0)
        s.session.disconnected()
        await asyncio.sleep(0.5)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()
        await s.say("send it to Bob and make it nice")

    s = play(scene, [SEND + 'done "Sent."'], then="wait", seconds=30)
    assert "done" not in states(s)
    assert "Sent." not in s.said


def test_an_unknown_step_is_still_looked_at_after_a_change():
    async def scene(s):
        s.check_model._first = 2
        await s.say("make it a bar chart")
        await asyncio.sleep(0.1)
        s.finish(s.actions[0]["id"], status="unknown")
        await asyncio.sleep(0.2)
        s.session.typed(m.Typed(1, "and make it blue", 2))
        s.obey = True

    s = play(scene, [BAR, 'change "a blue bar chart"'], then=BLUE + "done", obey=False, seconds=300)
    assert states(s)[-1] in ("done", "failed")


def test_after_a_lost_stop_the_question_stays_on_the_screen():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("wait not", utterance="u2", final=False)
        await asyncio.sleep(14)
        s.session.control(m.Control(1, "takeover", None))
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "resume", None))

    s = play(scene, ["wait", "wait"], then=BLUE, first=0.5, seconds=100)
    assert states(s)[-1] == "asking"
    assert len(states(s)) < 30


def test_done_is_judged_from_the_first_step_that_ran():
    steps = [f'click {30 * i + 30} {900 if i % 2 else 100} button "{i}"\n' for i in range(20)]

    async def scene(s):
        await s.say("open the report")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="stale")
        s.obey = True

    s = play(scene, ['click 9 9 button "New"', *steps], then="done", obey=False, seconds=60)
    assert states(s)[-1] == "done"


def test_a_late_step_cancels_the_done_of_its_answer():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.2)
        await s.say("wait", utterance="u2", final=False, gap=0.6)
        await s.say("wait", utterance="u2")
        await s.say("go on", utterance="u3")

    s = play(scene, [BAR + 'done "Bar."'], then="wait", first=0.6, seconds=20)
    assert "done" not in states(s)


def test_without_a_step_the_checker_sees_the_screen_from_when_it_was_asked():
    async def scene(s):
        await s.say("is it done yet")
        for _ in range(30):
            await asyncio.sleep(0.02)
            s.show()

    s = play(scene, then='done "Yes."', first=1.0, seconds=20)
    before, after = (p for p in s.check_model.asked[0].messages[-1].parts if hasattr(p, "data"))
    assert (before.number, after.number) == (1, 31)


@pytest.mark.parametrize(
    ("reason", "told"),
    [
        (None, "that control was not at that place"),
        ("target_not_found", "that control was not at that place"),
        ("target_changed", "that control was not at that place"),
        ("look_again", "the screen had changed"),
    ],
)
def test_a_stale_step_is_explained_by_its_reason(reason, told):
    async def scene(s):
        s.type("press ok")
        await asyncio.sleep(0.3)
        s.session.result(m.Result(1, s.actions[0]["id"], "stale", 1, reason))
        s.show()

    s = play(scene, ['click 5 5 button "OK"\ndone'], then="done", obey=False, seconds=6)
    assert told in s.heard_by_model(1)


@pytest.mark.parametrize(
    ("there", "named"),
    [(m.Target("Bold", "button"), '"Bold"'), (m.Target("", "link"), "a link without a name")],
)
def test_text_that_would_go_onto_a_button_is_explained(there, named):
    async def scene(s):
        s.type("write hi")
        await asyncio.sleep(0.3)
        s.session.result(
            m.Result(1, s.actions[0]["id"], "stale", 1, "target_changed", there, check="no_text")
        )
        s.show()

    s = play(scene, ['type field "Note" "hi"\ndone'], then="done", obey=False, seconds=6)
    heard = s.heard_by_model(1)
    for words in ("what has the keyboard takes no text", named, "Click the field first"):
        assert words in heard
    assert "not at that place" not in heard
