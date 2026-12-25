"""After a lost connection, nothing is planned or checked before a picture of the new one has come."""

import asyncio

from stage import play

from maximus_server import messages as m

BAR = 'click 500 300 button "Bar"'


async def lose(s, seconds=1.0):
    s.shows_again = False
    s.session.disconnected()
    await asyncio.sleep(seconds)
    s.session.reconnected(s.runtime, m.Hello(1, None, ()))


def test_the_model_is_not_asked_before_a_new_picture():
    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        await lose(s)
        asked = len(s.model.asked)
        await asyncio.sleep(8)
        assert len(s.model.asked) == asked
        s.show()
        await asyncio.sleep(0.5)
        assert len(s.model.asked) > asked

    play(scene, [BAR], seconds=0)


def test_without_a_new_picture_the_request_ends_and_says_why():
    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        await lose(s)
        await asyncio.sleep(9)
        assert s.states[-1] == ("working", 1)

    s = play(scene, then=BAR)
    assert s.states[-1] == ("failed", 1)
    assert s.said == ["I cannot see your screen any more. Please try again."]
    assert len(s.actions) == 1


def test_that_waits_for_the_end_of_a_sentence():
    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        await lose(s)
        looks, delay = [], s.session._delay
        s.session._delay = lambda: (looks.append(1), delay())[1]
        for n in range(12):
            await s.say("and then" + " please" * n, utterance="u2", gap=1, final=False)
        asked = len(s.model.asked)
        assert s.said == []
        assert len(looks) < 100  # it sleeps meanwhile
        await s.say("and then print it", utterance="u2")
        assert len(s.model.asked) == asked

    s = play(scene, then=BAR)
    assert s.states[-1][0] == "failed"


def test_a_request_that_begins_after_it_waits_for_a_new_picture_too():
    async def scene(s):
        await lose(s)
        await asyncio.sleep(20)
        await s.say("make it a bar chart")
        await asyncio.sleep(3)
        assert s.model.asked == []
        s.show()

    s = play(scene, [f"{BAR}\ndone"])
    assert s.labels == ["Bar"]
    assert "picture 2:" in s.heard_by_model(0)
    assert s.states[-1] == ("done", 1)


def test_a_step_from_before_is_not_said_to_have_changed_nothing():
    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        s.finish(s.actions[0]["id"], picture=False)
        await lose(s, 0.1)
        await asyncio.sleep(5)
        assert s.said == []
        s.show()

    s = play(scene, [f'{BAR}\ndone "Here it is."'], then='done "Here it is."')
    assert s.said == ["Here it is."]


def test_a_lost_session_keeps_only_the_pictures_that_a_check_needs():
    async def scene(s):
        s.obey = False
        for _ in range(5):
            s.show()
        await s.say("make it a bar chart")
        before = s.actions[-1]["frame"]
        for _ in range(5):
            s.show()
        s.session.disconnected()
        assert list(s.session.frames._frames) == [before]
        assert s.session.frames.latest is None
        assert s.session.conversation.pictures == 0
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()
        await asyncio.sleep(1)

    s = play(scene, [BAR], checks=["yes a1"], then="done", seconds=10)
    check = s.check_model.asked[0]
    assert check.pictures == 2
    assert s.model.asked[-1].pictures == 1


def test_a_lost_session_without_a_request_keeps_no_picture():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(3)
        assert s.states[-1][0] == "done"
        s.session.disconnected()
        assert s.session.frames._frames == {}
        assert s.session.conversation.pictures == 0
        assert "bar chart" in s.session.conversation.messages[1].text

    play(scene, [BAR + "\ndone"])


def test_numbers_of_pictures_may_begin_again():
    """The first picture of the new connection is shown, though the model has seen one with its number."""

    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.shown = 0
        s.show()
        await asyncio.sleep(2)

    s = play(scene, [BAR], then="wait")
    assert s.model.asked[-1].pictures == 1
