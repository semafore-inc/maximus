"""The device shows a reply only for the task that it works on, so that task has to be named first."""

import asyncio

import pytest
from stage import Stage, play, run_virtual

from maximus_server import messages as m
from maximus_server.testing.direct import DirectRuntime


def news(s):
    """What the device was told, without ``listening``: a state with its number, or a reply."""
    told = []
    for _, topic, d in s.events:
        if topic == m.SAY:
            told.append(d["text"])
        elif topic == m.TASK and d["state"] != "listening":
            told.append((d["state"], d["ask"]))
    return told


@pytest.mark.parametrize(
    "answer", ['done "It shows sales by month."', 'say "It shows sales by month."\ndone']
)
def test_an_answer_without_a_step_names_its_task_first(answer):
    async def scene(s):
        await s.say("what is this chart about")

    s = play(scene, then=answer)
    assert news(s) == [("working", 1), "It shows sales by month.", ("done", 1)]
    assert len({d["task"] for d in s.of(m.TASK) if d["state"] != "listening"}) == 1


def test_a_typed_question_is_answered_the_same_way():
    async def scene(s):
        s.session.typed(m.Typed(1, "what is this chart about?", 1))

    s = play(scene, ['done "Sales by month."'])
    assert news(s) == [("working", 1), "Sales by month.", ("done", 1)]


def test_a_failure_without_a_step_is_shown():
    async def scene(s):
        await s.say("what is this chart about")

    s = play(scene, ['fail "I cannot see a chart."'])
    assert news(s) == [("working", 1), "I cannot see a chart.", ("failed", 1)]


def test_the_second_question_replaces_the_first():
    async def scene(s):
        await s.say("what is this chart about")
        await asyncio.sleep(3)
        await s.say("and who made it", utterance="u2")

    s = play(scene, ['done "Sales."', 'done "Your team."'])
    assert news(s) == [("working", 1), "Sales.", ("done", 1), ("working", 2), "Your team.", ("done", 2)]


def test_side_talk_is_still_not_claimed():
    async def scene(s):
        await s.say("the milk is in the fridge")

    assert news(play(scene, ["ignore"])) == [("ignored", 1)]


def test_a_reply_while_the_person_goes_on_speaking_is_shown_and_closes_nothing():
    async def scene(s):
        await s.say("what is this chart about", final=False)
        await asyncio.sleep(2)

    s = play(scene, ['say "Sales by month."\nwait'], seconds=0)
    assert news(s)[:2] == [("working", 1), "Sales by month."]
    assert not {"done", "failed"} & {t["state"] for t in s.of(m.TASK)}


def test_nothing_is_done_when_the_end_of_the_question_was_lost():
    async def scene(s):
        await s.say("what is this chart about", final=False)
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        await asyncio.sleep(30)

    s = play(scene, then='done "Sales by month."')
    assert "done" not in {t["state"] for t in s.of(m.TASK)}


def after_a_lost_connection(scene, *args, **kwargs):
    """What the device is told on a new connection, when everything before it was lost."""

    async def main():
        s = Stage(*args, **kwargs)
        s.show()
        await scene(s)
        assert s.session.task is None
        s.session.disconnected()
        s.events.clear()
        s.runtime = DirectRuntime(s.on_event)
        s.runtime.session = s.session
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        await asyncio.sleep(1)
        s.runtime.close()
        return s

    return news(run_virtual(main()))


def test_the_answer_is_shown_after_a_lost_connection():
    async def scene(s):
        await s.say("what is this chart about")
        await asyncio.sleep(3)

    told = after_a_lost_connection(scene, ['done "Sales by month."'])
    assert told == [("working", 1), "Sales by month.", ("done", 1)]


def test_a_question_that_was_given_up_is_not_asked_again_after_a_lost_connection():
    async def scene(s):
        await s.say("open the settings")
        await asyncio.sleep(3)
        await s.say("never mind", utterance="u2")
        await asyncio.sleep(1)

    assert after_a_lost_connection(scene, ['ask "Which one?"', "done"]) == [("failed", 2)]


def test_words_without_an_open_number_are_answered_where_the_device_shows_it():
    async def scene(s):
        await s.say("what is this chart about")
        await asyncio.sleep(3)
        s.session.heard(m.WordUpdate("u9", "open the mail and print it", True))

    s = play(scene, then='done "Sales by month."', seconds=30)
    first, last = s.of(m.SAY)
    assert "say it again" in last["text"]
    assert last["task"] == first["task"]


def test_nothing_is_said_when_the_device_could_not_show_it():
    async def scene(s):
        await s.say("the milk is in the fridge")
        s.session.heard(m.WordUpdate("u9", "open the mail and print it", True))

    assert play(scene, then="ignore", seconds=30).said == []


@pytest.mark.parametrize("final", [True, False])
@pytest.mark.parametrize("end", ["done", "wait"])
def test_a_reply_claims_no_words_that_the_model_has_not_read(end, final):
    """Somebody else is spoken to while the model writes. That number gets an answer of its own."""

    async def scene(s):
        await s.say("what is this chart about", gap=0.3)
        await s.say("the milk is in the fridge", utterance="u2", final=final)

    s = play(scene, [f'say "Sales by month."\n{end}', "ignore"], then="done", first=1.5, seconds=8)
    first = [told for told in news(s) if told[1] == 1 or isinstance(told, str)]
    assert first[:2] == [("working", 1), "Sales by month."]
    assert {state for state, ask in (told for told in news(s) if isinstance(told, tuple)) if ask == 2} <= (
        {"ignored"} if final else set()
    )
    assert (("ignored", 2) in news(s)) == final


def test_an_answered_question_is_not_asked_again_after_a_lost_connection():
    async def scene(s):
        await s.say("open the settings")
        await asyncio.sleep(2)
        await s.say("the blue one", utterance="u2")
        await asyncio.sleep(2)
        s.before = len(s.of(m.SAY))
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))

    s = play(scene, ['ask "Which one?"', "done"])
    assert s.before == 1
    assert len(s.of(m.SAY)) == s.before
