"""The model was asked often enough, but the person is still speaking. Nothing may go round in circles then."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.runtime import Options
from maximus_server.session import LiveSession

STEPS = Options(check_each_step=False, max_alone=3)
MOST = 200  # questions that are begun in a scene. In a circle, no other session gets a turn any more


def turns(monkeypatch, scene, *args, seconds=5.0, **kwargs):
    """The stage after the scene, which must not begin a question far too often."""
    count, ask = [0], LiveSession._ask

    async def counted(self, *given):
        count[0] += 1
        if count[0] > MOST:
            raise SystemExit("it goes round in circles")
        await ask(self, *given)

    monkeypatch.setattr(LiveSession, "_ask", counted)
    return play(scene, *args, seconds=seconds, **kwargs)


@pytest.mark.parametrize("second", ["and", "and then", "make it blue"])
@pytest.mark.parametrize("ends", [False, True])
@pytest.mark.parametrize("after", [1, 4])
def test_too_many_questions_while_somebody_speaks(monkeypatch, second, ends, after):
    async def scene(s):
        await s.say("scroll down to the end", final=False)
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "asked", 2))
        s.session.heard(m.WordUpdate("u2", second, False))
        await asyncio.sleep(after)
        s.session.heard(m.WordUpdate("u1", "scroll down to the end", True))
        await asyncio.sleep(1)
        s.asked = len(s.model.asked)
        s.session.heard(m.WordUpdate("u2", second, False))
        await asyncio.sleep(1)
        if ends:
            s.session.heard(m.WordUpdate("u2", f"{second} stop at the top", True))

    s = turns(monkeypatch, scene, then="scroll 5 5 0 200\n", options=STEPS, first=0.01, seconds=60)
    assert s.asked > 3
    assert s.of(m.TASK)[-1]["state"] == "asking"
    assert "This takes longer than I expected. Shall I go on?" in s.said
    if ends:  # the new words are read, and count from the beginning again
        assert len(s.model.asked) > s.asked


@pytest.mark.parametrize(("words", "goes_on"), [("yes", True), ("ja bitte", True), ("", False)])
def test_too_many_questions_end_in_one_question_to_the_person(monkeypatch, words, goes_on):
    """Each one costs money. Nothing is asked or sent until they answer, and nothing has failed."""

    async def scene(s):
        await s.say("scroll down to the end")
        await asyncio.sleep(30)
        s.asked, s.sent = len(s.model.asked) + len(s.check_model.asked), len(s.actions)
        assert s.states[-1][0] == "asking"
        assert len(s.said) == 1
        if words:
            await s.say(words, utterance="u2")

    options = Options(max_alone=10)
    s = turns(monkeypatch, scene, then="scroll 5 5 0 200\n", options=options, first=0.01, seconds=30)
    assert s.asked <= 12
    assert (len(s.actions) > s.sent) is goes_on
    assert "failed" not in [state for state, _ in s.states]
