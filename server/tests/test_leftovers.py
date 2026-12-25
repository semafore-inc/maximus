"""Words belong to the numbered request during which their sound began, and Stop ends that request."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.joining import Part
from maximus_server.leftovers import KEEP, Leftovers

BAR = 'click 800 300 button "Bar"\n'
RED = 'click 200 300 button "Red"\n'
TRACKS = pytest.mark.parametrize("track", ["words", "microphone"])


def asked(s, ask, source=None):
    s.session.control(m.Control(s.session.epoch, "asked", ask, source))


def typed(s, text, ask):
    s.session.typed(m.Typed(s.session.epoch, text, ask))


def stop(s):
    s.session.control(m.Control(s.session.epoch + 1, "stop"))


def begin(s, track, number):
    if track == "microphone":
        s.session.sound_began("mic", number)


def say(s, track, number, text, final=False, epoch=None):
    if track == "words":
        s.session.heard(m.WordUpdate(f"u{number}", text, final, epoch=epoch))
    else:
        s.session.spoken(Part("mic", number, text, "final" if final else "live"))


def tasks(s, state):
    return [t.get("ask") for t in s.of(m.TASK) if t["state"] == state]


def read(s):
    return " ".join(x.text for talk in s.model.asked for x in talk.messages if x.role == "user")


# ---- after a Stop


@TRACKS
def test_the_first_words_of_a_stopped_sentence_are_not_the_next_request(track):
    async def scene(s):
        asked(s, 1)
        begin(s, track, 1)
        await asyncio.sleep(0.4)
        stop(s)
        await asyncio.sleep(0.2)
        say(s, track, 1, "turn it red", epoch=1)
        await asyncio.sleep(0.2)
        say(s, track, 1, "turn it red please", final=True, epoch=1)
        await asyncio.sleep(0.2)
        asked(s, 2)
        begin(s, track, 2)
        await asyncio.sleep(0.2)
        say(s, track, 2, "make it a bar chart", final=True, epoch=2)

    s = play(scene, then=BAR + "done")
    assert s.labels == ["Bar"]
    assert "red" not in read(s)
    assert tasks(s, "done") == [2]


def test_words_that_come_after_the_next_request_began_are_known_by_their_epoch():
    async def scene(s):
        asked(s, 1)
        stop(s)
        asked(s, 2)
        await asyncio.sleep(0.1)
        say(s, "words", 1, "never mind", final=True, epoch=1)
        say(s, "words", 2, "make it a bar chart", final=True, epoch=2)

    s = play(scene, then=BAR + "done")
    assert s.labels == ["Bar"]
    assert "never mind" not in read(s)


def test_recognised_sound_that_began_before_stop_does_not_count_after_the_next_request():
    async def scene(s):
        asked(s, 1)
        begin(s, "microphone", 1)
        stop(s)
        asked(s, 2)
        begin(s, "microphone", 2)
        say(s, "microphone", 1, "never mind", final=True)
        say(s, "microphone", 2, "make it a bar chart", final=True)

    s = play(scene, then=BAR + "done")
    assert s.labels == ["Bar"]
    assert "never mind" not in read(s)


def test_a_dont_that_comes_after_stop_still_keeps_a_step_from_being_taken():
    async def scene(s):
        asked(s, 1)
        stop(s)
        say(s, "words", 1, "don't send it", final=True, epoch=1)
        typed(s, "write to Bob", 2)

    s = play(scene, then='click 500 500 button "Send"\ndone', seconds=10)
    assert s.labels == []


@TRACKS
def test_a_typed_request_after_stop_does_not_let_old_words_in(track):
    async def scene(s):
        asked(s, 1)
        begin(s, track, 1)
        stop(s)
        typed(s, "make it a bar chart", 2)
        say(s, track, 1, "never mind", final=True)

    assert play(scene, then=BAR + "done").labels == ["Bar"]


@TRACKS
def test_words_after_a_stop_before_the_first_request_wait_for_a_number_too(track):
    """The device had no reason to number anything yet. That does not mean that it never will."""

    async def scene(s):
        stop(s)
        begin(s, track, 1)
        for final in (False, True):
            say(s, track, 1, "turn it red", final=final, epoch=2)
        await asyncio.sleep(0.3)
        typed(s, "make it a bar chart", 1)

    s = play(scene, then=BAR + "done")
    assert s.labels == ["Bar"]
    assert "red" not in read(s)


@pytest.mark.parametrize("state", ["lost", "gap", "final"])
def test_speech_that_seemed_over_before_stop_does_not_come_back(state):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(Part("mic", 1, "delete", state))
        await asyncio.sleep(0.2)
        stop(s)
        asked(s, 2)
        s.session.spoken(Part("mic", 1, "delete all the files", "final"))
        s.session.spoken(Part("mic", 2, "make it a bar chart", "final"))

    s = play(scene, then=BAR + "done", seconds=10)
    assert "all the files" not in " ".join([read(s), *(t["title"] for t in s.of(m.TASK))])


def test_a_request_from_going_on_ends_the_wait_after_stop_too():
    async def scene(s):
        asked(s, 1)
        stop(s)
        asked(s, 2, "resume")
        await asyncio.sleep(1)
        say(s, "words", 3, "make it a bar chart", final=True, epoch=2)  # overtakes its number
        asked(s, 3, "speech")

    s = play(scene, then=BAR + "done", seconds=40)
    assert s.labels == ["Bar"]
    assert 3 not in tasks(s, "ignored")


# ---- the names by themselves


def test_old_names_are_forgotten():
    left = Leftovers()
    for start in (0, 1000):
        left.stop(float(start))
        for i in range(500):
            left.begins(f"u{start + i}", start + 1.0)
        assert len(left._early) == KEEP
    left.numbered(1001.0)
    assert max(len(left._open), len(left._over)) <= KEEP


def test_speech_that_overtakes_its_number_counts():
    left = Leftovers()
    left.stop(1.0)
    left.begins("new", 5.0)
    left.numbered(5.3)
    assert not left.is_one("new", 5.5)


def test_speech_long_before_its_number_does_not_count():
    left = Leftovers()
    left.stop(1.0)
    left.begins("old", 1.1)
    left.numbered(5.3)
    assert left.is_one("old", 5.5)


def test_speech_that_is_noticed_late_belongs_to_the_time_when_it_began():
    left = Leftovers()
    left.stop(10.0)
    left.begins("old", 9.0)
    left.numbered(10.5)
    assert left.is_one("old", 11.0)
    assert not left.is_one("new", 11.0)


def test_a_second_stop_ends_what_began_after_the_first():
    left = Leftovers()
    left.stop(1.0)
    left.begins("early", 1.5)
    left.stop(2.0)
    left.numbered(2.1)
    assert left.is_one("early", 2.2)


# ---- lost and closed numbers


def reconnect(s, waiting=()):
    s.session.reconnected(s.runtime, m.Hello(s.session.epoch, "t", waiting))


def test_work_under_a_new_number_is_named_before_its_first_step():
    """The device has closed the first number by itself. Nobody told the server."""

    async def scene(s):
        typed(s, "turn it red", 1)
        await asyncio.sleep(0.12)
        s.session.disconnected()
        await asyncio.sleep(0.5)
        reconnect(s)
        await asyncio.sleep(0.3)
        asked(s, 2, "speech")
        say(s, "words", 2, "make it a bar chart", final=True, epoch=1)

    s = play(scene, then=BAR + "done", seconds=10)
    known = set()
    for _, topic, message in s.events:
        if topic == m.TASK and message["state"] in ("working", "asking"):
            known.add((message["task"], message["ask"]))
        elif topic == m.ACTION:
            assert (message["task"], message["ask"]) in known
    assert "Bar" in s.labels
    assert s.actions[-1]["ask"] == 2


@pytest.mark.parametrize("source", ["speech", None])
def test_the_next_sentence_does_not_take_the_number_of_a_lost_one(source):
    async def scene(s):
        asked(s, 1, source)
        await asyncio.sleep(0.5)
        s.session.disconnected()
        await asyncio.sleep(0.5)
        reconnect(s)
        asked(s, 1, source)
        await asyncio.sleep(0.5)
        asked(s, 2, source)
        say(s, "words", 2, "make it a bar chart", final=True, epoch=1)

    s = play(scene, then=BAR + "done", seconds=40)
    assert {a["ask"] for a in s.actions} == {2}
    assert tasks(s, "done") == [2]
    assert 2 not in tasks(s, "ignored")


def test_a_number_that_the_server_first_hears_of_after_the_connection_was_lost():
    """The device repeats it at once, and the next speech has already begun."""

    async def scene(s):
        await asyncio.sleep(0.5)
        s.session.disconnected()
        reconnect(s)
        asked(s, 1)
        await asyncio.sleep(0.01)
        asked(s, 2)
        await asyncio.sleep(0.2)
        say(s, "words", 2, "make it a bar", epoch=1)
        await asyncio.sleep(0.2)
        say(s, "words", 2, "make it a bar chart", final=True, epoch=1)

    s = play(scene, then=BAR + "done", seconds=40)
    assert {a["ask"] for a in s.actions} == {2}
    assert tasks(s, "done") == [2]
    assert tasks(s, "ignored") == []


def test_speech_that_begins_right_after_a_new_connection_is_heard():
    async def scene(s):
        reconnect(s)
        asked(s, 1)
        await asyncio.sleep(0.2)
        say(s, "words", 1, "make it a bar chart", final=True, epoch=1)

    s = play(scene, then=BAR + "done")
    assert (s.labels, tasks(s, "done")) == (["Bar"], [1])


# ---- what an ``asked`` is for


def test_the_device_says_what_opened_a_request():
    def parse(**more):
        return m.parse_control({"v": 1, "epoch": 1, "event": "asked", "ask": 3, **more}).source

    assert (parse(**{"from": "speech"}), parse(**{"from": "resume"})) == ("speech", "resume")
    assert (parse(), parse(**{"from": "the future"}), parse(**{"from": ["x"]})) == (None, None, None)


def test_a_request_that_going_on_opened_waits_for_no_words():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.02)
        s.session.control(m.Control(1, "takeover"))
        await asyncio.sleep(0.5)
        s.session.control(m.Control(1, "resume"))
        await asyncio.sleep(0.5)  # longer than a guess would allow
        asked(s, 2, "resume")

    s = play(scene, then=BAR + "done", seconds=40)
    assert s.actions[-1]["ask"] == 2
    assert tasks(s, "done") == [2]
    assert tasks(s, "ignored") == []


def test_speech_right_after_going_on_waits_for_its_words():
    async def scene(s):
        typed(s, "turn it red", 1)
        await asyncio.sleep(0.02)
        s.session.control(m.Control(1, "takeover"))
        await asyncio.sleep(0.5)
        s.session.control(m.Control(1, "resume"))
        asked(s, 2, "speech")
        await asyncio.sleep(0.1)
        say(s, "words", 2, "make it a bar chart", epoch=1)
        await asyncio.sleep(0.3)
        say(s, "words", 2, "make it a bar chart", final=True, epoch=1)

    s = play(scene, then=BAR + "done", seconds=10)
    assert s.actions[-1]["ask"] == 2
    assert tasks(s, "done")[-1] == 2


@pytest.mark.parametrize("source", ["speech", None])
def test_speech_that_no_recogniser_hears_is_answered(source):
    """The app learned too late that this server has no ears. No words will ever come for the number."""

    async def scene(s):
        asked(s, 1, source)

    s = play(scene, seconds=40)
    assert tasks(s, "ignored") == [1]
    assert s.actions == []
