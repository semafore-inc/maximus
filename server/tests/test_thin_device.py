"""The device's side: numbers of requests, the live view, lost connections, memory, and the switch."""

import asyncio

import pytest
from thin_stage import BODY, Stage, play, typed

from maximus_server import app
from maximus_server import messages as m
from maximus_server.models.scripted import ScriptedModel
from maximus_server.session import LiveSession
from maximus_server.settings import BadSettings, Settings
from maximus_server.thin.session import ThinSession


def test_a_number_is_answered_at_once():
    async def scene(s):
        s.number("u1")
        assert s.states == ["listening"]
        await s.say("open safari")

    s = play(scene, ['open "Safari"', "done"])
    assert s.states[-1] == "done"
    assert all(a["ask"] == 1 for a in s.actions)


def test_a_number_without_words_is_ignored_in_the_end():
    s = play(lambda s: s.number("u1"), seconds=40)
    assert s.states[-1] == "ignored"


def test_a_slow_model_does_not_leave_the_device_without_an_answer():
    async def scene(s):
        await s.say("open safari")

    s = play(scene, ['open "Safari"', "done"], first=8, seconds=30)
    working = next(at for at, t, d in s.events if t == m.TASK and d["state"] == "working")
    assert working - s.events[0][0] < 6


def test_the_live_view_is_confirmed_and_starts_nothing():
    async def scene(s):
        s.session.view(m.View(0, "live"))
        s.show()
        await asyncio.sleep(12)

    s = play(scene)
    seen = s.of(m.SEEN)
    assert seen[-1]["frame"] == 2
    assert len(seen) >= 3
    assert s.model.asked == []


def test_after_a_lost_connection_it_looks_at_a_new_picture_first():
    async def scene(s):
        s.type("write hi")
        await asyncio.sleep(1)
        s.session.disconnected()
        asked = len(s.model.asked)
        await asyncio.sleep(2)
        assert len(s.model.asked) == asked
        s.session.reconnected(s.runtime, m.Hello(0, "x", ()))
        await asyncio.sleep(2)
        assert len(s.model.asked) == asked
        s.show()

    s = play(scene, [BODY, "wait", "done"])
    assert "connection was lost" in s.question(-1)
    assert s.end == "done"


@pytest.mark.parametrize("words", ["stop", "never mind"])
def test_what_ended_the_work_is_answered_again_after_a_lost_connection(words):
    """The device may have missed that answer. Without it, it would wait and then say that nobody answered."""

    async def scene(s):
        await s.say("open safari")
        await asyncio.sleep(0.2)
        await s.say(words, utterance="u2")
        s.events.clear()  # lost with the connection
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(0, "x", ()))

    s = play(scene, first=3)
    assert [(one["state"], one["ask"]) for one in s.of(m.TASK)] == [("ignored", 1), ("ignored", 2)]


def test_without_a_new_picture_the_request_fails():
    async def scene(s):
        s.type("write hi")
        await asyncio.sleep(1)
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(0, "x", ()))

    s = play(scene, [BODY], seconds=15)
    assert s.end == "failed"
    assert "screen" in s.said[-1]


def test_clear_memory_forgets_everything():
    async def scene(s):
        s.type("open zebra")
        await asyncio.sleep(3)
        s.session.control(m.Control(0, "clear_memory"))
        s.show()
        s.type("continue")

    s = play(scene, ['fail "No."', "done"])
    assert "zebra" not in s.question(1)


def test_lasting_wishes_are_told_and_kept():
    async def scene(s):
        s.session.instructions(m.Instructions(0, "Always use Firefox"))
        s.session.forget()
        s.show()
        s.type("open the browser")

    s = play(scene, ["done"])
    assert "Always use Firefox" in s.model.asked[0].messages[0].text


def test_a_step_that_the_person_did_by_hand_is_told():
    async def scene(s):
        s.session.control(m.Control(0, "local", local=m.Local("scroll down", "scroll", True)))
        s.type("go on reading")

    s = play(scene, ["done"])
    assert "scroll down" in s.question(0)


def test_it_is_open_only_while_there_is_work():
    async def scene(s):
        assert not s.session.is_open
        s.type("open safari")
        assert s.session.is_open
        await asyncio.sleep(5)
        assert not s.session.is_open

    play(scene, ['open "Safari"', "done"])


def test_what_the_log_of_a_session_needs():
    s = play(typed("open safari"), ['open "Safari"', "done"])
    assert isinstance(s.session.speeds(), str)
    assert isinstance(s.session.waits(), str)
    assert s.session.counters["typed"] == 1


# ---- the switch ------------------------------------------------------------------------------------

ENV = {"MAXIMUS_MODEL": "x", "MAXIMUS_MODEL_URL": "http://127.0.0.1:1"}


def test_the_thin_loop_does_the_work_unless_the_old_one_is_asked_for():
    assert Settings.from_env(ENV).thin is True
    assert Settings.from_env({**ENV, "MAXIMUS_LOOP": "thin"}).thin is True
    assert Settings.from_env({**ENV, "MAXIMUS_LOOP": " Old "}).thin is False
    with pytest.raises(BadSettings, match="MAXIMUS_LOOP"):
        Settings.from_env({**ENV, "MAXIMUS_LOOP": "thick"})


@pytest.mark.parametrize(("thin", "kind"), [(False, LiveSession), (True, ThinSession)])
def test_the_agent_takes_the_loop_that_was_asked_for(thin, kind):
    connections = app.Connections(ScriptedModel(), None, None, None, voice=lambda: False, thin=thin)
    assert type(connections._session(Stage().runtime)) is kind


def test_the_device_says_whether_it_takes_a_text_without_a_field():
    hello = {"v": 1, "epoch": 0, "waiting": []}
    assert m.parse_hello(hello).untargeted_type is False
    assert m.parse_hello({**hello, "untargeted_type": True}).untargeted_type is True
    assert m.parse_hello({**hello, "untargeted_type": "yes"}).untargeted_type is False
