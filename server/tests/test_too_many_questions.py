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
    # Nobody ever hears the end of the second sentence, or the person has finished it.
    assert s.of(m.TASK)[-1]["state"] == ("failed" if ends else "asking")
    if ends:  # the new words are read, and count from the beginning again
        assert len(s.model.asked) > s.asked


def test_the_failure_is_said_once_the_person_has_finished(monkeypatch):
    async def scene(s):
        await s.say("scroll down to the end", final=False)
        await asyncio.sleep(3)
        assert not s.said
        s.session.heard(m.WordUpdate("u1", "scroll down to the end", True))

    s = turns(monkeypatch, scene, then="scroll 5 5 0 200\n", options=STEPS, first=0.01, seconds=8)
    assert s.said == ["This takes more steps than I expected. Please have a look."]
    assert s.of(m.TASK)[-1]["state"] == "failed"
