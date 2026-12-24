"""Nobody answers "Please say it again". The request then ends as ``failed``, and never before that."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.runtime import Options

SAY_AGAIN = Options().say_again


def model(turn):
    return 'click 700 700 button "Blue"\ndone' if "blue" in turn.messages[-1].text else "wait"


def tasks(s):
    return [(at, d["state"], d["ask"], d["title"]) for at, topic, d in s.events if topic == m.TASK]


def ends(s):
    return [t for t in tasks(s) if t[1] in ("done", "failed")]


def asked_at(s):
    """When the person was last asked to say it again."""
    return max(at for at, topic, d in s.events if topic == m.SAY and "say it again" in d["text"])


async def cut(s, words="turn it red"):
    await s.say(words, final=False)
    s.session.disconnected()
    await asyncio.sleep(1)
    s.session.reconnected(s.runtime, m.Hello(s.session.epoch, None, ()))


@pytest.mark.parametrize("words", ["turn it red", "delete the old drafts", "do not", "हटाओ मत"])
def test_the_request_fails_once_the_question_has_run_out(words):
    s = play(lambda s: cut(s, words), [], then=model, seconds=120)
    ((at, state, ask, title),) = ends(s)
    assert (state, ask, title) == ("failed", 1, "")
    assert SAY_AGAIN <= at - asked_at(s) <= SAY_AGAIN + 1
    assert s.actions == []
    assert tasks(s)[-1][1] == "failed"


def test_it_does_not_fail_while_the_question_is_open():
    s = play(cut, [], then=model, seconds=SAY_AGAIN - 2)
    assert ends(s) == []
    assert tasks(s)[-1][1] == "asking"


def test_an_answer_in_time_is_carried_out():
    async def scene(s):
        await cut(s)
        await asyncio.sleep(SAY_AGAIN - 5)
        await s.say("make it blue", utterance="u2")

    s = play(scene, [], then=model, seconds=60)
    assert s.labels == ["Blue"]
    assert [state for _, state, _, _ in ends(s)] == ["done"]


def test_words_after_the_end_are_a_request_of_their_own():
    async def scene(s):
        await cut(s)
        await asyncio.sleep(SAY_AGAIN + 10)
        await s.say("make it blue", utterance="u2")

    s = play(scene, [], then=model, seconds=60)
    assert s.labels == ["Blue"]
    assert [(state, ask) for _, state, ask, _ in ends(s)] == [("failed", 1), ("done", 2)]
    assert not any("red" in part.text for part in s.model.asked[-1].messages)


def test_earlier_work_is_not_ended_by_it():
    """That request was heard to its end. It waits for the person, as before."""

    async def scene(s):
        s.type("open the report")
        await asyncio.sleep(0.02)
        s.ask = 1
        await cut(s, "but do not")

    s = play(scene, [], then=model, first=0.5, seconds=60)
    assert ends(s) == []
