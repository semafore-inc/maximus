"""After a silence the device sends no picture until the server has said something about the new request."""

import asyncio
from itertools import pairwise

import pytest
from stage import Stage, play, run_virtual

from maximus_server import messages as m

NEVER = 10_000.0  # seconds until the model says its first word
CLICK = 'click 5 5 button "General"\nwait'


def tasks(s, ask):
    return [t["state"] for t in s.of(m.TASK) if t["ask"] == ask]


def first_news(s, ask):
    """When the device first heard about this request."""
    news = (at for at, topic, d in s.events if topic in (m.TASK, m.ACTION) and d.get("ask") == ask)
    return next(news, None)


def play_blind(scene, *args, seconds=5.0, **kwargs):
    """Like ``play``, but no picture ever comes."""

    async def main():
        stage = Stage(*args, **kwargs)
        await scene(stage)
        await asyncio.sleep(seconds)
        stage.runtime.close()
        assert stage.runtime.failures == []
        return stage

    return run_virtual(main())


@pytest.mark.parametrize("sound", ["um", "Hey", "Hey Sam", "thanks"])
def test_a_sound_is_answered_once(sound):
    async def scene(s):
        await s.say(sound, final=False)

    s = play(scene, first=NEVER, seconds=3)
    assert tasks(s, 1) == ["listening"]
    assert s.events[0][0] == 0


@pytest.mark.parametrize("player", [play, play_blind])
def test_the_first_words_are_answered_at_once(player):
    async def scene(s):
        await s.say("open", "open the", "open the settings")

    s = player(scene, first=NEVER)
    assert first_news(s, 1) == pytest.approx(0, abs=0.01)
    assert tasks(s, 1)[0] == "listening"


def test_typed_words_are_answered_at_once():
    async def scene(s):
        s.session.typed(m.Typed(1, "open the settings", 1))

    s = play_blind(scene, first=NEVER)
    assert first_news(s, 1) == pytest.approx(0, abs=0.01)


def test_a_new_request_during_work_is_answered_at_once_and_replaces_nothing():
    """The device may have closed the earlier request long ago, without the server knowing."""

    async def scene(s):
        await s.say("open the settings")
        await asyncio.sleep(60)
        s.at = asyncio.get_running_loop().time()
        await s.say("and then", utterance="u2", final=False)

    s = play(scene, [CLICK], then='ask "Which one?"', seconds=1)
    assert first_news(s, 2) == pytest.approx(s.at, abs=0.01)
    assert len({t["task"] for t in s.of(m.TASK)[1:]}) == 1
    assert len({t["rev"] for t in s.of(m.TASK)}) == 1


@pytest.mark.parametrize("busy", [False, True])
def test_speech_is_answered_before_its_first_word(busy):
    """After a silence the device sends no picture before that, and the first word must not wait for one."""

    async def scene(s):
        if busy:
            await s.say("open the settings", utterance="u0")
            await asyncio.sleep(60)
        s.at = asyncio.get_running_loop().time()
        s.session.control(m.Control(1, "asked", 2, "speech"))

    s = play(scene, then='ask "Which one?"', seconds=1)
    assert first_news(s, 2) == s.at
    assert tasks(s, 2) == ["listening"]


def test_a_noise_is_listened_to_and_then_ignored():

    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))

    s = play(scene, seconds=60)
    assert set(tasks(s, 1)[:-1]) == {"listening"}
    assert tasks(s, 1)[-1] == "ignored"


def test_talk_with_somebody_else_is_ignored_as_soon_as_it_is_known():
    async def scene(s):
        await s.say("Hey Sam", "Hey Sam are you there")

    assert tasks(play(scene, then="ignore"), 1) == ["listening", "ignored"]


def test_what_may_be_for_somebody_else_is_not_shown():
    async def scene(s):
        await s.say("the milk is in the fridge")

    s = play(scene, then="ignore")
    assert tasks(s, 1) == ["listening", "ignored"]
    assert {t["title"] for t in s.of(m.TASK)} == {""}


def test_words_that_come_before_their_number_are_answered_with_it():
    async def scene(s):
        await s.say("make it red")  # so that the server knows that this device has numbers
        s.session.heard(m.WordUpdate("u2", "open the settings", False))
        await asyncio.sleep(0.1)
        s.session.control(m.Control(1, "asked", 2))
        s.at = asyncio.get_running_loop().time()

    s = play(scene, first=NEVER, seconds=1)
    assert first_news(s, 2) == pytest.approx(s.at, abs=0.01)


def test_words_whose_end_was_lost_are_not_answered_with_listening_again():
    async def scene(s):
        await s.say("open the settings", final=False)
        s.session.disconnected()
        await asyncio.sleep(1)
        s.cut = len(s.events)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))

    s = play(scene, first=NEVER, seconds=60)
    after = [d["state"] for _, topic, d in s.events[s.cut :] if topic == m.TASK]
    assert after != []
    assert set(after) <= {"asking", "failed"}


def test_a_whole_request_is_answered_again_on_a_new_connection():
    async def scene(s):
        await s.say("open the settings")
        s.session.disconnected()
        await asyncio.sleep(1)
        s.cut = len(s.events)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        await asyncio.sleep(0.01)
        assert [d["ask"] for _, topic, d in s.events[s.cut :] if topic == m.TASK] == [1]

    play(scene, first=NEVER)


def test_somebody_who_speaks_without_a_pause_hears_from_the_server_every_20_seconds():
    async def scene(s):
        words = "open"
        for n in range(300):
            words += f" word{n}"
            await s.say(words, final=False, gap=0.3)

    s = play(scene, first=NEVER, seconds=1)
    times = [at for at, topic, _ in s.events if topic == m.TASK]
    assert max(b - a for a, b in pairwise([*times, 90.0])) <= 20
