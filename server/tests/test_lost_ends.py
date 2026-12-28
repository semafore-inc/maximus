"""Words whose end was lost: only a question may follow, until the person speaks again."""

import asyncio
import pathlib
import re

import pytest
from stage import play

import maximus_server
from maximus_server import messages as m
from maximus_server.joining import REACT_S, Part

CLICK = 'click 5 5 tab "General"\nwait'
CUT = "open the settings and click general"


def break_off(s, away=0.1):
    async def scene():
        s.session.disconnected()
        await asyncio.sleep(away)
        s.session.reconnected(s.runtime, m.Hello(s.session.epoch, None, ()))
        s.show()

    return scene()


async def lose_connection(s, name):
    await break_off(s)


async def lose_the_words(s, name):
    s.session.heard(m.WordUpdate(name, "", True))


async def say_that_it_is_cut(s, name):
    """The recogniser on the device broke off, and the device says so with the words that it has."""
    known = s.session._transcript.get(name)
    body = {"v": 1, "epoch": s.session.epoch, "utterance": name, "final": True, "cut": True}
    s.session.heard(m.parse_words({**body, "text": known.text if known else ""}))


async def fall_silent(s, name):
    await asyncio.sleep(12.1)


async def until_asked(s):
    """Until the person was asked to say it again, and their next words can be the answer."""
    while not s.session._speech.was_asked():  # noqa: ASYNC110
        await asyncio.sleep(0.25)
    await asyncio.sleep(REACT_S)


CUTS = [lose_connection, lose_the_words, say_that_it_is_cut, fall_silent]


def after(s, start, topic):
    return [d for _, t, d in s.events[start:] if t == topic]


def check_only_asks(s, start, ask):
    """Since event ``start``, nothing but a question or a failure went out for ``ask``, and no input step at all."""
    assert after(s, start, m.ACTION) == []
    states = {t["state"] for t in after(s, start, m.TASK) if t["ask"] == ask}
    assert states <= {"asking", "failed"}
    assert "asking" in {t["state"] for t in after(s, start, m.TASK)}


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("slow", [0.05, 1.0])
def test_a_first_request_whose_end_is_lost_gets_only_a_question(cut, slow):
    marks = []

    async def scene(s):
        await s.say(CUT, final=False, gap=0.1)
        marks.append(len(s.events))
        await cut(s, "u1")
        if cut is fall_silent:
            marks.append(len(s.events) if s.states[-1][0] != "asking" else marks.pop())

    s = play(scene, [CLICK] * 9, first=slow, seconds=60)
    if cut is not fall_silent:
        check_only_asks(s, marks[0], 1)
    assert [state for state, _ in s.states][-2:] == ["asking", "failed"]  # nobody answered in time
    assert s.said


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("words", ["and make the title blue", "and then click", "Hey", "wait"])
def test_earlier_work_waits_for_the_next_words(cut, words):
    marks = []

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(1)
        await s.say(words, utterance="u2", final=False, gap=0.05)
        if cut is fall_silent:
            await asyncio.sleep(11.96)
            marks.append(len(s.events))
            await asyncio.sleep(0.2)
        else:
            marks.append(len(s.events))
            await cut(s, "u2")
        await asyncio.sleep(100)

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.7, seconds=1)
    check_only_asks(s, marks[0], 2)


@pytest.mark.parametrize("cut", CUTS)
def test_the_next_words_let_the_work_go_on(cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(20)
        s.before = len(s.actions)
        await s.say("open the settings and click general please", utterance="u2")

    s = play(scene, [], then=CLICK, first=1.0, seconds=3)
    assert len(s.actions) > s.before
    assert s.actions[-1]["ask"] == 2


def test_the_rest_of_the_sentence_lets_the_work_go_on():
    async def scene(s):
        await s.say("open the", final=False, gap=0.05)
        await break_off(s)
        await asyncio.sleep(1)
        assert s.labels == []
        await s.say(CUT)

    s = play(scene, [CLICK, "done"], first=0.4)
    assert s.labels == ["General"]
    assert "working" in {state for state, _ in s.states}


@pytest.mark.parametrize("again", ["", "  ", CUT])
@pytest.mark.parametrize("final", [False, True])
@pytest.mark.parametrize("cut", CUTS)
def test_an_update_without_new_words_releases_nothing(again, final, cut):
    if final and again == CUT:
        pytest.skip("that is the end of the sentence")
    marks = []

    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        marks.append(len(s.actions))
        for _ in range(20):
            s.session.heard(m.WordUpdate("u1", again, final))
            await asyncio.sleep(1)

    s = play(scene, [], then=CLICK, first=0.4, seconds=60)
    assert len(s.actions) == marks[0]
    assert [state for state, _ in s.states][-2:] == ["asking", "failed"]


@pytest.mark.parametrize("name", ["u2", "u3"])
@pytest.mark.parametrize("later", [0, 50])
def test_an_empty_update_of_new_speech_releases_nothing(name, later):
    marks = []

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(0.5)
        await s.say("and then stop", utterance="u2", final=False, gap=0.05)
        await break_off(s)
        marks.append(len(s.actions))
        await asyncio.sleep(later)
        await s.say("", "", utterance=name, final=False)
        await asyncio.sleep(1)
        await s.say("", utterance=name)

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.2, seconds=60)
    assert len(s.actions) == marks[0]


def test_side_talk_releases_nothing():
    marks = []

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(0.5)
        await s.say("and then stop", utterance="u2", final=False, gap=0.05)
        await break_off(s)
        marks.append(len(s.actions))
        await asyncio.sleep(5)
        await s.say("Hey Sam are you there", utterance="u3")

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.2, seconds=60)
    assert len(s.actions) == marks[0]


def test_words_that_the_model_ignores_release_nothing():
    async def scene(s):
        await s.say("sort the list", final=False, gap=0.05)
        await break_off(s)
        await until_asked(s)
        await s.say("the blue one is nice", utterance="u2")

    s = play(
        scene, then=lambda t: "ignore" if "blue" in t.messages[-1].text else CLICK, first=0.3, seconds=60
    )
    assert s.actions == []
    first, *later = [t["state"] for t in s.of(m.TASK) if t["ask"] == 1]
    assert first == "listening"  # before the connection was lost
    assert set(later) == {"asking", "failed"}


def test_later_words_count_when_the_first_ones_were_for_somebody_else():
    async def scene(s):
        await s.say("sort the list", final=False, gap=0.05)
        await s.say("and stop", utterance="u2", final=False, gap=0.05)
        await break_off(s)
        await asyncio.sleep(5)
        await s.say("the blue one is nice", utterance="u3")
        s.session.typed(m.Typed(1, "click general", 4))

    s = play(scene, ["wait", "ignore"], then=CLICK, first=0.8, seconds=5)
    assert "General" in s.labels


def test_a_done_that_was_being_checked_waits_too():
    marks = []

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(0.12)
        await s.say("and then", utterance="u2", final=False, gap=0.01)
        marks.append(len(s.events))
        await break_off(s)

    s = play(scene, ['click 5 5 tab "Sort"\ndone "Sorted."'], then='done "Sorted."', seconds=60)
    check_only_asks(s, marks[0], 2)


def test_speech_that_had_no_words_when_the_connection_was_lost_may_have_said_stop():
    marks = []

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(0.5)
        s.session.control(m.Control(1, "asked", 2))
        await asyncio.sleep(0.05)
        marks.append(len(s.events))
        await break_off(s)

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.2, seconds=60)
    check_only_asks(s, marks[0], 2)
    assert s.said


@pytest.mark.parametrize("state", ["live", "final", "gap", "lost"])
def test_words_after_a_gap_release_nothing_by_themselves(state):
    """ "Don't", a gap, "click general"."""

    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, "open the settings", "lost"))
        await asyncio.sleep(0.5)
        s.session.spoken(Part("mic", 2, "click general", state))

    s = play(scene, [], then=CLICK, first=0.1, seconds=60)
    assert s.actions == []
    states = [t["state"] for t in s.of(m.TASK)]
    assert states[0] == "listening"  # before a word was heard
    assert set(states[1:-1]) == {"asking"}
    assert states[-1] == "failed"  # nobody answered in time


def test_a_gap_holds_the_work_and_its_end_lets_it_go_on():
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, CUT, "gap"))
        await asyncio.sleep(2)
        assert s.actions == []
        s.session.spoken(Part("mic", 1, "", "over"))

    s = play(scene, [CLICK, "done"], first=0.1)
    assert s.labels == ["General"]


def test_words_that_go_on_after_their_request_was_given_up_may_say_stop_too():
    marks = []

    async def scene(s):
        await s.say("make it a bar chart", final=False, gap=0.05)
        s.session.typed(m.Typed(1, "stop", 2))
        await asyncio.sleep(3)
        await s.say("make it a bar chart and", final=False)
        s.session.typed(m.Typed(1, "sort the list", 3))
        await asyncio.sleep(0.5)
        await s.say("make it a bar chart and then", final=False)
        marks.append(len(s.actions))
        await break_off(s)

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.1, seconds=60)
    assert len(s.actions) == marks[0]


def test_a_settled_sentence_without_an_end_does_not_take_the_next_one_along():
    async def scene(s):
        await s.say("make it a bar chart", final=False, gap=0.05)
        s.session.typed(m.Typed(1, "stop", 2))
        await asyncio.sleep(3)
        await s.say("make it a bar chart and", final=False)
        s.session.heard(m.WordUpdate("u1", "", True))
        s.ask = 2
        await s.say("open the settings", utterance="u3")

    s = play(scene, then=CLICK, first=0.1, seconds=2)
    assert s.labels[-1] == "General"
    assert s.actions[-1]["ask"] == 3


# ---- Which words count as the person's next words


async def lose_silent_requests(s, count):
    for _ in range(count):
        s.ask += 1
        s.session.control(m.Control(1, "asked", s.ask))
    await break_off(s)


@pytest.mark.parametrize("count", [1, 2, 3])
def test_a_sentence_after_several_lost_requests_without_words_is_read(count):
    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(1)
        await lose_silent_requests(s, count)
        await asyncio.sleep(5)
        await s.say("open the settings", utterance="u2")

    s = play(scene, ["wait"], then=CLICK, seconds=20)
    assert s.labels[-1:] == ["General"]


@pytest.mark.parametrize("gap", [10, 11.5])
@pytest.mark.parametrize("first", [0.05, 1.0, 3.0])
def test_a_whole_sentence_counts_although_an_older_one_falls_silent_after_it(gap, first):
    async def scene(s):
        await s.say("and then click", final=False)
        await asyncio.sleep(gap)
        await s.say("open the settings", utterance="u2")

    s = play(scene, then=CLICK, first=first, seconds=60)
    assert "General" in s.labels
    assert not s.session._way_out.held


def test_a_sentence_from_before_the_lost_end_does_not_make_up_for_it():
    """The empty end comes after the typed sentence, so there may have been more words after it, too."""

    async def scene(s):
        await s.say("but not that", final=False)
        s.type("open the settings")
        await asyncio.sleep(0.05)
        s.session.heard(m.WordUpdate("u1", "", True))
        s.sent = len(s.actions)

    s = play(scene, then=CLICK, first=0.5, seconds=60)
    assert s.session._way_out.held
    assert len(s.actions) == s.sent


def test_a_sentence_for_somebody_else_does_not_make_up_for_an_older_one():
    async def scene(s):
        await s.say("open the settings", final=False)
        await asyncio.sleep(5)
        await s.say("not yet", utterance="u2")

    s = play(scene, ["wait", "ignore"], then="wait", seconds=300)
    assert s.states[-1][0] in ("asking", "failed")


@pytest.mark.parametrize("numbered", [True, False])
@pytest.mark.parametrize("cut", ["empty end", "connection"])
def test_the_end_of_an_older_sentence_says_nothing_new(numbered, cut):
    async def scene(s):
        s.ask = 0 if numbered else None
        await s.say("sort the list", final=False, gap=0.05)
        await s.say("and then stop", utterance="u2", final=False, gap=0.05)
        if cut == "connection":
            await break_off(s)
        else:
            s.session.heard(m.WordUpdate("u2", "", True))
        s.sent = len(s.actions)
        await asyncio.sleep(1)
        s.session.heard(m.WordUpdate("u1", "sort the list", True))
        assert s.session._way_out.held

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.3, seconds=3)
    assert len(s.actions) == s.sent


@pytest.mark.parametrize("sound", ["um", "uh well", "Hey", "hello"])
def test_a_sound_or_a_greeting_releases_nothing_yet(sound):
    async def scene(s):
        await s.say("make it a bar chart", final=False, gap=0.05)
        await break_off(s)
        await until_asked(s)
        await s.say(sound, utterance="u2", final=False)
        assert s.session._way_out.held
        await s.say(f"{sound} open the settings", utterance="u2")
        assert not s.session._way_out.held

    play(scene, then=CLICK, seconds=5)


def test_a_second_sentence_that_falls_silent_during_our_question_is_not_forgotten_with_it():
    """The question runs out, and then the recogniser says the same unfinished words once more."""

    async def scene(s):
        await s.say("but not that", final=False)
        await asyncio.sleep(24)
        await s.say("and", utterance="u2", final=False)
        await asyncio.sleep(45)
        assert s.states[-1][0] == "failed"
        before = len(s.events)
        await s.say("and", utterance="u2", final=False)
        await asyncio.sleep(5)
        assert [
            d for _, topic, d in s.events[before:] if topic == m.ACTION or d.get("state") == "working"
        ] == []

    play(scene, then=CLICK, seconds=0)


def test_only_one_place_sends_steps_and_task_messages():
    source = pathlib.Path(maximus_server.__file__).parent
    senders = {
        path.name
        for path in source.rglob("*.py")
        if not {"testing", "thin"} & set(path.parts)  # the thin loop has a rule of its own
        and re.search(r"publish\(\s*(?:m\.)?(?:TASK|ACTION)\b", path.read_text())
    }
    assert senders == {"way_out.py"}


@pytest.mark.parametrize("known", ["", "delete the old report"])
def test_a_sentence_that_the_device_calls_cut_starts_nothing(known):
    """Also if its first words come with the message that says so. The rest could have been "from the list only"."""

    async def scene(s):
        if known:
            await s.say(known, final=False)
        else:
            s.ask += 1
            s.session.control(m.Control(s.session.epoch, "asked", s.ask))
        words = {"utterance": "u1", "text": "delete the old report and the", "final": True, "cut": True}
        s.session.heard(m.parse_words({"v": 1, "epoch": s.session.epoch, **words}))
        await asyncio.sleep(10)

    s = play(scene, then='click 5 5 button "Delete"\ndone', first=0.3)
    assert s.actions == []
    assert s.states[-1][0] == "asking"
