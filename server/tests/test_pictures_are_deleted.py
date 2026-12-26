"""How long pictures of the live view are kept, and what happens to the work when the screen goes away."""

import asyncio
import gc
from types import FunctionType, ModuleType

import pytest
from stage import play
from test_live_view import BAR, feed, looks

from maximus_server import messages as m
from maximus_server.conversation import Conversation, Picture
from maximus_server.runtime import Options
from maximus_server.seeing import Frame, Frames

PATIENT = Options(patience=60, answer=60)
BLUE = 'click 700 300 button "Blue"\n'


def bytes_in(session):
    """Every bytes object that the session holds, wherever it is. Not those of the stage around it."""
    seen, found, todo = set(), [], [session]
    apart = {id(session.runtime), id(session._model), id(session._checker)}
    while todo:
        one = todo.pop()
        if (
            id(one) in seen
            or id(one) in apart
            or isinstance(one, type | ModuleType | FunctionType | asyncio.AbstractEventLoop)
        ):
            continue
        seen.add(id(one))
        if isinstance(one, bytes):
            found.append(one)
        if gc.is_tracked(one) or isinstance(one, tuple | dict):
            todo += gc.get_referents(one)
    return found


def kept(session):
    """The numbers of all pictures that the session still has anywhere."""
    talk = [p.number for x in session.conversation.messages for p in x.parts if isinstance(p, Picture)]
    turn = session._turn
    held = [turn.frame.number] if turn is not None and turn.frame is not None else []
    latest = [session.frames.latest.number] if session.frames.latest is not None else []
    return sorted({*session.frames._frames, *talk, *held, *latest})


def by_words(talk):
    """A model that does what the newest words of the person ask for, once."""
    said = [
        line for x in talk.messages for line in x.text.splitlines() if line.startswith(("heard", "typed"))
    ]
    done = sum(x.role == "assistant" for x in talk.messages)
    step = BLUE if said and "blue" in said[-1] else BAR
    return "done" if f"{step.split(chr(34))[1]}" in talk.messages[-1].text and done else step + "done"


# ---- Ten seconds ---------------------------------------------------------------------------------


def test_only_the_last_ten_seconds_are_kept():
    async def scene(s):
        await looks(s, "live")
        for _ in range(40):
            await feed(s, 1)
            assert min(kept(s.session)) >= s.shown - 10 * 4
        s.shown_last = s.shown

    s = play(scene, seconds=0)
    assert len(kept(s.session)) >= 30  # "this one" may be about a moment that is some seconds ago


def test_a_screen_that_stands_still_leaves_only_the_newest_picture():
    async def scene(s):
        await looks(s, "live")
        await feed(s, 5)

    s = play(scene, seconds=11)
    assert kept(s.session) == [s.shown]


def test_what_the_model_was_shown_goes_with_the_request():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await feed(s, 8)
        assert s.states[-1][0] == "done"
        assert s.session.conversation.pictures == 0
        await asyncio.sleep(11)
        assert kept(s.session) == [s.shown]
        await s.say("make it blue", utterance="u2")

    s = play(scene, then=by_words, seconds=8)
    assert s.labels == ["Bar", "Blue"]  # and the next request works with the words of the first
    assert "bar chart" in "\n".join(x.text for x in s.model.asked[-1].messages)
    assert kept(s.session) == [s.shown]


def test_a_request_that_was_given_up_leaves_no_picture():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart", gap=1)
        await s.say("never mind", utterance="u2")

    s = play(scene, [BAR + "wait"], seconds=20)
    assert s.session.task is None
    assert kept(s.session) == [s.shown]


def test_a_question_that_nobody_answers_keeps_no_picture_for_ever():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a chart")
        await feed(s, 3)

    s = play(scene, then='ask "Which one?"', seconds=200)
    assert s.states[-1][0] == "ignored"
    assert kept(s.session) == [s.shown]


def test_a_long_request_still_knows_how_it_began():
    """The check compares with the picture from before the first step, also after more than ten seconds."""

    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await feed(s, 20)
        s.finish(s.actions[0]["id"])

    s = play(scene, then=by_words, obey=False, seconds=8)
    assert s.states[-1][0] == "done"
    assert s.check_model.asked[-1].pictures == 2


def test_a_shorter_talk_that_is_prepared_between_requests_has_no_picture():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await asyncio.sleep(8)
        s.session.conversation = s.session.conversation.add("user", "x" * 70_000)
        s.session._maybe_tidy()

    s = play(scene, then=by_words, options=Options(read_ahead=True), seconds=20)
    shorter = [talk for talk in s.model.warmed if "What happened earlier" in talk.messages[1].text]
    assert [talk.pictures for talk in shorter[:1]] == [0]
    assert (s.session.counters["shortened"], s.session.conversation.pictures) == (1, 0)


# ---- Deleted at once -----------------------------------------------------------------------------


def off(s):
    s.session.view(m.View(s.session.epoch, "off"))


def clear(s):
    s.session.control(m.Control(s.session.epoch, "clear_memory"))


def lose(s):
    s.session.disconnected()


@pytest.mark.parametrize("view", ["live", "request"])
@pytest.mark.parametrize("end", [off, clear, lose])
@pytest.mark.parametrize("busy", [False, True])
def test_everything_is_deleted_at_once(view, end, busy):
    async def scene(s):
        await looks(s, view)
        await s.say("make it a bar chart")
        await feed(s, 1 if busy else 8)
        assert kept(s.session)
        end(s)
        s.left = kept(s.session)

    assert play(scene, then=by_words, first=3 if busy else 0.05, seconds=5).left == []


def test_a_question_that_outlived_its_request_ends_with_the_screen():
    """The check said that all is done while the model was still being asked. Found in random sessions."""

    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart", gap=0.02)
        while s.session.task is None or s.session._turn is None:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        s.session._end_task("done")
        assert kept(s.session) == [1]
        await looks(s, "off")
        s.left = kept(s.session)

    assert play(scene, first=3, seconds=5, breaks=0).left == []


def test_a_picture_that_comes_after_off_is_thrown_away():
    async def scene(s):
        await looks(s, "live", 1)
        before = s.session.frames.arrive()  # one in parts, that is still being put together
        await looks(s, "off", 1)
        late = s.session.frames.arrive()
        s.session.picture(Frame(89, 1, 1, "image/png", b"late"), arrival=before)
        s.show()
        s.session.picture(Frame(90, 1, 1, "image/png", b"late"), arrival=late)
        s.left = kept(s.session)
        s.session.picture(Frame(92, 1, 1, "image/png", b"older"), arrival=before)
        await asyncio.sleep(1.1)  # nobody has said that the screen is shown again
        await looks(s, "live")
        s.session.picture(Frame(91, 1, 1, "image/png", b"later"), arrival=late)
        assert kept(s.session) == []
        s.show()

    s = play(scene, seconds=1)
    assert s.left == []
    assert kept(s.session) == [s.shown]


def test_a_picture_that_began_before_the_off_does_not_wait_for_the_next_view():
    async def scene(s):
        await looks(s, "live", 1)
        before = s.session.frames.arrive()
        await looks(s, "off", 1)
        s.session.picture(Frame(89, 1, 1, "image/png", b"late"), arrival=before)
        await looks(s, "live")
        s.left = kept(s.session)

    assert play(scene, seconds=1).left == []


def test_without_a_view_nothing_changes_when_the_connection_is_lost():
    async def scene(s):
        await s.say("make it a bar chart")
        s.session.disconnected()

    assert kept(play(scene, then=by_words, first=1).session) == [1]


# ---- A pause or a locked screen ------------------------------------------------------------------


@pytest.mark.parametrize("back", [0.2, 5])
def test_the_work_ends_with_a_pause(back):
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await looks(s, "off", back)
        s.at = len(s.events)
        await looks(s, "live")
        await feed(s, 30)

    s = play(scene, then=by_words, first=0.5, seconds=5)
    assert s.actions == []
    assert s.session.task is None
    assert {topic for _, topic, _ in s.events[s.at :]} == {m.SEEN}


def test_what_is_said_after_a_pause_gets_a_new_picture_first():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await looks(s, "off", 5)
        await looks(s, "live")
        await s.say("make it blue", utterance="u2", gap=0.3)
        assert s.actions == []
        s.show()

    s = play(scene, then=by_words, first=0.5, seconds=8)
    assert s.labels == ["Blue"]
    assert s.actions[0]["frame"] == 2
    assert s.actions[0]["ask"] == 2


@pytest.mark.parametrize("wait", [0.0, 0.3, 4.0])
def test_a_request_from_a_pause_acts_only_once_the_screen_is_back(wait):
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await looks(s, "off", wait)
        s.session.typed(m.Typed(1, "make it blue", 2))
        await asyncio.sleep(0.3)
        assert s.actions == []
        await looks(s, "live", 0.1)
        s.show()

    s = play(scene, then=by_words, first=0.5, seconds=8)
    assert s.labels == ["Blue"]
    assert (s.actions[0]["frame"], s.actions[0]["ask"]) == (2, 2)


def test_a_request_that_follows_another_at_once_is_kept():
    """The device ended one and shows the screen for the next. Its messages came a little out of order."""

    async def scene(s):
        await looks(s, "request")
        s.type("make it blue")
        await asyncio.sleep(0.1)
        await looks(s, "off", 0.05)
        await looks(s, "request")
        s.show()

    s = play(scene, then=by_words, first=0.5, seconds=8)
    assert s.labels == ["Blue"]
    assert s.actions[0]["frame"] == 2


def test_words_that_were_being_said_at_the_pause_ask_for_nothing():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it", final=False)
        await looks(s, "off", 3)
        await looks(s, "live")
        s.show()
        s.session.heard(m.WordUpdate("u1", "make it a bar chart", True))

    s = play(scene, then=by_words, first=0.5, seconds=8)
    assert s.actions == []
    assert s.session.task is None


def test_after_a_pause_the_model_is_not_asked_before_a_new_picture():
    async def scene(s):
        await looks(s, "live")
        await looks(s, "off", 1)
        s.session.typed(m.Typed(1, "make it blue", 1))
        await looks(s, "off", 4)
        s.before = len(s.model.asked)
        await looks(s, "live", 2)
        assert len(s.model.asked) == s.before
        s.show()

    s = play(scene, then=lambda t: BLUE + "done" if t.pictures else "wait", options=PATIENT, seconds=8)
    assert s.labels == ["Blue"]


def test_a_pause_stops_the_questions_to_the_model_at_once():
    async def scene(s):
        await looks(s, "request")
        await s.say("make it a bar chart", gap=0.1)
        s.finish(s.actions[0]["id"], "failed", picture=False)
        await looks(s, "off", 5)

    s = play(scene, then=BAR + "wait", obey=False, seconds=5)
    assert len(s.model.asked) == 1


def test_a_step_that_waited_when_the_screen_went_away_is_not_sent():
    async def scene(s):
        await looks(s, "request")
        await s.say("make the list tidy", final=False, gap=1)
        assert s.session._gate.queue
        await looks(s, "off", 0.05)
        await looks(s, "request")
        s.at = len(s.model.asked)
        s.session.heard(m.WordUpdate("u1", "make the list tidy", True))
        await asyncio.sleep(0.5)
        assert s.actions == []
        s.show()

    s = play(scene, then='click 5 50 button "Delete"\nwait', seconds=5)
    assert 1 not in {a["frame"] for a in s.actions}


def test_a_pause_that_ends_in_a_lost_connection_ends_the_work_too():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await looks(s, "off", 0.3)
        s.session.disconnected()
        s.at = len(s.events)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        await looks(s, "live")
        s.show()

    s = play(scene, then=by_words, first=0.5, seconds=20)
    assert s.session.task is None
    assert {topic for _, topic, _ in s.events[s.at :]} == {m.SEEN}


def test_a_picture_from_before_a_pause_is_not_confirmed_after_it():
    async def scene(s):
        await looks(s, "live", 1)
        await looks(s, "off", 1)
        s.at = len(s.events)
        await looks(s, "live", 1)
        assert len(s.events) == s.at
        s.show()

    s = play(scene, seconds=1)
    assert [d["frame"] for _, _, d in s.events[s.at :]] == [2]


# ---- The parts -----------------------------------------------------------------------------------


def test_a_talk_without_its_pictures_keeps_the_words():
    talk = Conversation().add("system", "a").add("user", "picture 3:", Picture(3, "image/png", b"x"), "b")
    bare = talk.without_pictures()
    assert (talk.pictures, bare.pictures) == (1, 0)
    assert bare.messages[1].text == "picture 3:\n(not kept)\nb"


def test_old_pictures_go_but_not_the_newest_nor_those_for_a_check():
    frames = Frames()
    for number, now in enumerate((0.0, 1.0, 2.0, 3.0), start=1):
        frames.add(Frame(number, number, 1, "image/png", b"x"), now=now)
    frames.keep_for_check({1})
    frames.expire(2.5)
    assert [n for n in range(1, 5) if frames.get(n)] == [1, 4]
    frames.expire(99)
    assert (frames.latest.number, frames.get(4)) == (4, frames.latest)


# ---- Nothing is left anywhere --------------------------------------------------------------------

SECRET = b"a picture of something private"


async def cleared(s):
    s.session.control(m.Control(1, "clear_memory"))


async def paused(s):
    await looks(s, "off")


async def lost(s):
    s.session.disconnected()


@pytest.mark.parametrize("way", [cleared, paused, lost])
@pytest.mark.parametrize("answer", ['done "A cat."', 'ask "Which one?"', 'wait "the cat is gone"'])
def test_no_byte_of_a_picture_is_left_anywhere(way, answer):
    async def scene(s):
        await looks(s, "live")
        s.show(SECRET)
        await s.say("what is this")
        await asyncio.sleep(3)
        assert SECRET in bytes_in(s.session)
        await way(s)
        await asyncio.sleep(3)
        assert SECRET not in bytes_in(s.session)

    play(scene, then=answer, seconds=0)


def test_the_last_question_does_not_keep_its_picture():
    async def scene(s):
        await looks(s, "live")
        s.show(SECRET)
        await s.say("what is this")
        await asyncio.sleep(3)
        s.show()
        await asyncio.sleep(12)
        assert SECRET not in bytes_in(s.session)

    play(scene, then='done "A cat."', seconds=0)
