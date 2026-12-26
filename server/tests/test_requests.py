"""Numbered requests, and what the contract says about who may start work and when it ends."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.asks import Asks
from maximus_server.runtime import Options

BAR = 'click 500 300 button "Bar"\n'
BLUE = 'click 100 300 button "Blue"\n'
KEEP = Options()


def asked(stage, number, epoch=1):
    stage.ask = None  # this test sends the numbers itself
    stage.session.control(m.Control(epoch, "asked", number))


def tasks(stage):
    return [(t["state"], t.get("ask")) for t in stage.of(m.TASK)]


# ---- the numbers by themselves


def test_a_number_counts_once_its_words_are_complete():
    asks = Asks()
    asks.opened(1, 0.0)
    asks.words("u1", 0.3)
    assert (asks.heard, asks.due) == (None, False)
    asks.finished("u1")
    assert (asks.heard, asks.due) == (1, True)
    asks.told()
    assert not asks.due


def test_the_next_speech_does_not_complete_with_the_last():
    asks = Asks()
    asks.opened(1, 0.0)
    asks.words("u1", 0.3)
    asks.opened(2, 1.0)  # the person speaks again before the first words are final
    asks.finished("u1")
    assert asks.heard == 1
    asks.words("u2", 1.4)
    asks.finished("u2")
    assert asks.heard == 2


def test_words_that_overtake_their_number():
    asks = Asks()
    asks.words("u1", 0.0)
    asks.opened(1, 0.01)
    asks.finished("u1")
    assert asks.heard == 1


def test_a_noise_has_no_words():
    asks = Asks()
    asks.opened(1, 0.0)
    asks.opened(2, 5.0)
    asks.expire(1.0, patience=1.0, silence=12.0)
    assert (asks.heard, asks.not_ours) == (None, (1,))
    assert asks.next_noise(patience=1.0, silence=12.0) == 6.0
    asks.ignored(1)
    assert asks.not_ours == ()


def test_somebody_who_still_says_um_is_not_a_noise_yet():
    asks = Asks()
    asks.opened(1, 0.0)
    asks.noise("u1", 0.5, final=False)
    asks.noise("u1", 9.0, final=False)
    asks.expire(20.0, patience=6.0, silence=12.0)
    assert asks.not_ours == ()
    asks.words("u1", 20.5)
    asks.finished("u1")
    assert asks.heard == 1


# ---- in a session


def test_the_number_is_repeated_from_the_first_step_on():
    async def scene(s):
        asked(s, 1)
        await s.say("make it a bar", "make it a bar chart", "make it a bar chart please", gap=0.4)

    s = play(scene, [BAR, "wait"], then="done")
    assert tasks(s)[:2] == [("listening", 1), ("working", 1)]
    assert s.actions[0]["ask"] == 1
    assert s.actions[0]["from_partial"]
    assert tasks(s)[-1] == ("done", 1)


def test_typing_starts_a_request_without_any_speech():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 7))

    s = play(scene, [BAR + "done"])
    assert s.labels == ["Bar"]
    assert tasks(s)[:2] == [("listening", 7), ("working", 7)]
    assert tasks(s)[-1] == ("done", 7)


def test_more_detail_is_answered_without_a_new_rev():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        s.session.typed(m.Typed(1, "and make it blue", 2))

    s = play(scene, [BAR, BLUE + "done"], obey=False, seconds=0.5)
    assert ("working", 2) in tasks(s)
    assert {t["rev"] for t in s.of(m.TASK)} == {1}


@pytest.mark.parametrize("answers", [["ignore"], []])
def test_side_talk_is_closed_with_its_number(answers):
    """Once found by the model, and once by the rules without asking it."""
    words = "I like the red one" if answers else "Hey Sam, did you eat yet"

    async def scene(s):
        asked(s, 3)
        await s.say(words)

    s = play(scene, answers)
    assert tasks(s) == [("listening", 3), ("ignored", 3)]
    assert {t["title"] for t in s.of(m.TASK)} == {""}  # what was said to someone else is not repeated


def test_side_talk_during_work_keeps_the_work():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)
        await s.say("Hey Sam, did you eat yet")

    s = play(scene, [BAR], obey=False, seconds=20)
    assert tasks(s)[-2:] == [("ignored", 2), ("working", 1)]  # the second is the sign of life
    by_ask = {t["ask"]: t["task"] for t in s.of(m.TASK)}
    assert by_ask[1] != by_ask[2]


def test_side_talk_that_only_the_model_recognises_keeps_the_work():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)
        await s.say("I like the red one")
        await asyncio.sleep(1)
        s.finish(s.actions[0]["id"])

    s = play(scene, [BAR, "ignore", BLUE + "done"], obey=False, seconds=0.5)
    assert ("ignored", 2) in tasks(s)
    assert ("working", 2) not in tasks(s)
    assert [a["ask"] for a in s.actions] == [1, 1]


def test_work_does_not_take_a_number_before_it_knows_who_the_words_were_for():
    """Slow models get eight seconds. After that the number stays with the work, and is not ignored."""

    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)
        s.model._first = 6  # so slow that the words are answered before it has read them
        await s.say("I like the red one")
        await asyncio.sleep(5)
        assert tasks(s)[-1] == ("listening", 2)  # which claims nothing

    s = play(scene, [BAR], then="ignore", obey=False, seconds=20)
    assert ("working", 2) not in tasks(s)
    assert ("ignored", 2) in tasks(s)
    assert tasks(s)[-1] == ("working", 1)


def test_giving_up_with_new_words_ends_the_earlier_work():
    """``ignored`` would only answer the new words, and the work would go on."""

    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)
        await s.say("never mind")

    s = play(scene, [BAR], obey=False)
    assert tasks(s)[-1] == ("failed", 2)
    assert s.of(m.TASK)[-1]["title"] == ""


def test_what_was_ignored_is_told_again_after_a_reconnection():
    async def scene(s):
        s.shows_again = False
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)
        await s.say("Hey Sam, did you eat yet")
        s.events.clear()  # lost with the connection
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))

    s = play(scene, [BAR], obey=False, seconds=0.5)
    assert tasks(s) == [("working", 1), ("ignored", 2)]


def test_a_noise_without_work_is_answered_late():
    """The person may still be speaking, so until then the device only hears that somebody is there."""

    async def scene(s):
        asked(s, 1)

    s = play(scene, seconds=40)
    assert tasks(s)[-1] == ("ignored", 1)
    assert set(tasks(s)[:-1]) == {("listening", 1)}
    assert s.events[0][0] == 0
    assert 20 < s.events[-1][0] < 30


def test_a_noise_during_work_keeps_the_work():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)

    s = play(scene, [BAR], obey=False, seconds=9)
    assert tasks(s) == [("listening", 1), ("working", 1), ("listening", 2), ("ignored", 2)]
    assert len(s.actions) == 1


def test_a_slow_model_does_not_leave_the_request_unanswered():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(8)
        assert tasks(s) == [("listening", 1), ("working", 1)]  # the first does not count as an answer

    play(scene, [BAR], first=12)


def test_going_on_after_a_takeover_is_answered_at_once():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        s.session.control(m.Control(1, "takeover"))
        s.session.control(m.Control(1, "resume"))
        asked(s, 2)
        assert tasks(s)[-1] == ("working", 2)

    play(scene, [BAR], obey=False)


def test_a_new_request_is_not_closed_by_an_older_failure():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.03)
        s.session.typed(m.Typed(1, "or tell me why not", 2))

    s = play(scene, ['fail "No chart here."', 'fail "There is no chart."'])
    assert [t for t in tasks(s) if t[0] == "failed"] == [("failed", 2)]
    assert len(s.model.asked) == 2


def test_after_stop_nothing_is_said_about_older_requests():
    async def scene(s):
        asked(s, 1)
        await s.say("make it a", final=False)
        s.session.control(m.Control(2, "stop"))
        s.events.clear()
        await s.say("make it a bar chart")
        await asyncio.sleep(8)
        assert tasks(s) == []
        s.session.typed(m.Typed(2, "make it a bar chart", 2))

    s = play(scene, [BAR + "done"])
    assert tasks(s)[-1] == ("done", 2)


def test_nothing_is_proposed_after_the_request_is_done():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))

    s = play(scene, [BAR + "done"], then=BLUE, seconds=30)
    assert s.labels == ["Bar"]


def test_the_first_step_waits_for_a_picture_from_this_request():
    """The screen is off between requests, so the last picture may be old."""

    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(3)
        s.session.typed(m.Typed(1, "now make it blue", 2))
        await asyncio.sleep(0.3)
        s.show()

    s = play(scene, [BAR + "done", BLUE + "done"])
    assert s.labels == ["Bar", "Blue"]
    assert s.actions[1]["frame"] > s.actions[0]["frame"] + 1


# ---- results


def test_a_long_approval_is_waited_for():
    async def scene(s):
        s.session.typed(m.Typed(1, "send it", 1))
        await asyncio.sleep(120)
        assert len(s.actions) == 1
        assert len(s.model.asked) == 1
        s.finish(s.actions[0]["id"])

    s = play(scene, ['click 5 5 button "Send"\ndone'], obey=False)
    assert len(s.actions) == 1
    assert tasks(s)[-1] == ("done", 1)


def test_new_words_during_an_approval_do_not_send_the_step_again():
    send = 'click 5 5 button "Send"\n'

    async def scene(s):
        s.session.typed(m.Typed(1, "send it", 1))
        await asyncio.sleep(5)
        s.session.typed(m.Typed(1, "yes the one to Priya", 2))
        await asyncio.sleep(5)

    s = play(scene, [send, send], obey=False)
    assert len(s.actions) == 1


def test_a_plan_stops_at_the_step_that_did_not_work():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a blue bar chart", 1))
        await asyncio.sleep(0.2)
        s.finish(s.actions[0]["id"], "stale")

    s = play(scene, [BAR + BLUE * 3, "wait"], obey=False, first=0.02, per_piece=0.02, seconds=0.3)
    assert s.labels == ["Bar"]


def test_a_picture_from_before_a_step_does_not_show_what_it_did():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.02)
        s.show()  # after the model was asked, and before the step
        await asyncio.sleep(0.2)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(0.5)
        assert len(s.model.asked) == 2
        s.show()

    s = play(scene, [BAR, BAR, "done"], obey=False)
    assert len(s.model.asked) == 3
    assert "picture 3:" in s.heard_by_model(2)


def test_steps_that_are_always_refused_are_not_sent_for_ever():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        for _ in range(100):
            await asyncio.sleep(0.2)
            for action in s.actions:
                s.finish(action["id"], "stale")

    s = play(scene, then=BAR, obey=False)
    assert 2 <= len(s.actions) <= KEEP.max_setbacks
    assert tasks(s)[-1] == ("failed", 1)


# ---- memory


def test_clear_memory_ends_the_request_and_empties_the_log():
    async def scene(s):
        s.session.typed(m.Typed(1, "write hunter2", 1))
        await asyncio.sleep(0.2)
        s.session.control(m.Control(1, "clear_memory"))
        assert tasks(s)[-1] == ("ignored", 1)
        assert s.session.log.since(0) == []
        assert len(s.session.conversation.messages) == 1
        assert s.session.frames.latest is None

    s = play(scene, [BAR], obey=False)
    assert "hunter2" not in repr(s.session.conversation)


@pytest.mark.parametrize("slow", [0.1, 3, 6, 9])
def test_side_talk_that_a_slow_model_recognises_late_keeps_the_work(slow):
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        s.ask = 1
        await asyncio.sleep(slow + 0.2)
        await s.say("the meeting is at noon")
        await asyncio.sleep(2 * slow + 1)
        s.finish(s.actions[0]["id"])

    def model(talk):
        text = talk.messages[-1].text
        return BAR if "typed" in text else "ignore" if "noon" in text else "done"

    s = play(scene, then=model, first=slow, obey=False, seconds=60)
    state, ask = tasks(s)[-1]
    assert state == "done"
    answered = {a for t, a in tasks(s) if t == "ignored"} | set(range(ask + 1))
    assert answered >= {1, 2}  # nothing keeps the screen on
    assert len({t["task"] for t in s.of(m.TASK) if t["state"] != "ignored"}) == 1
