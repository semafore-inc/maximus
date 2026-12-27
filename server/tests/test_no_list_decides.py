"""No list of words decides whom somebody talks to, or whether they give a request up. The model does.

A "stop" or a "never mind" still stops everything at once. Only what happens then is up to the model.
"""

import asyncio

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.models import ModelError
from maximus_server.runtime import Options

STEP = 'click 300 200 button "Bar"\n'
NEXT = 'click 500 400 button "Legend"\n'
UNDO = 'click 700 800 button "Undo the order"\n'
NEVER = 100.0


class Lost(Stage):
    """A device that never says what became of a step."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.drops = False


@pytest.mark.parametrize(
    "text",
    [
        "Hi Anna, open the settings",  # somebody may call it Anna
        "Hello World is the file to open",
        "I'm on a call so mute the music",
        "ok Google Docs is where it goes",
    ],
)
def test_words_that_look_like_talk_with_somebody_else_can_be_a_request(text):
    async def scene(s):
        await s.say(text)

    s = play(scene, [STEP + "done"])
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"


def test_talk_with_somebody_else_ends_quietly_once_the_model_says_so():
    async def scene(s):
        await s.say("Hey Sam, did you eat yet")

    s = play(scene, ["ignore"])
    assert (s.actions, s.said) == ([], [])
    assert s.states[-1][0] == "ignored"
    assert len(s.model.asked) == 1


GIVES_UP = ["stop", "never mind", "forget it", "cancel that", "no wait stop", "okay please stop"]


@pytest.mark.parametrize("text", GIVES_UP)
def test_giving_up_stops_everything_at_once(text):
    """The device drops its steps in the same moment, however long the model takes to say what was meant."""

    async def scene(s):
        await s.say("make it a bar chart")
        assert s.labels == ["Bar"]
        s.model._first = NEVER
        s.before = asyncio.get_running_loop().time()
        await s.say(text, utterance="u2")

    s = play(scene, [STEP], obey=False)
    changed = next(at for at, topic, data in s.events if topic == m.TASK and data["rev"] == 2)
    assert changed == s.before
    assert len(s.actions) == 1


@pytest.mark.parametrize("text", GIVES_UP)
def test_the_model_says_that_the_request_is_given_up(text):
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say(text, utterance="u2")
        s.heard = s.heard_by_model()

    s = play(scene, [STEP, "done"], obey=False)
    assert text in s.heard
    assert "stopped" in s.heard
    assert s.session.task is None
    assert (len(s.actions), s.said) == (1, [])
    assert s.states[-1][0] == "failed"  # the earlier work ends, not only the new words
    assert s.check_model.asked == []  # nobody asks whether what was given up has worked


def test_what_the_model_says_to_it_is_shown():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("never mind", utterance="u2")

    s = play(scene, [STEP, 'done "Okay. The chart is as it was."'], obey=False)
    assert s.said == ["Okay. The chart is as it was."]
    assert s.session.task is None


def test_cancel_that_can_be_about_something_on_the_screen():
    async def scene(s):
        await s.say("open the orders")
        await asyncio.sleep(1)
        await s.say("cancel that", utterance="u2")

    means = 'change "undo the order"'
    then = by_words(orders=STEP, not_sent_yet=UNDO + "done", request_changed=UNDO, cancel_that=means)
    s = play(scene, then=then)
    assert s.labels == ["Bar", "Undo the order"]
    assert s.check_model.asked  # it did something, so that is looked at as always


def test_a_step_after_a_stop_goes_out_only_if_the_model_writes_it_twice():
    """It may have missed the stop. One more look costs little, and a step that nobody wants costs more."""

    async def scene(s):
        await s.say("make a bar chart with a legend")
        await asyncio.sleep(1)
        await s.say("stop", utterance="u2")

    def slips(talk):
        newest = talk.messages[-1].text
        return (
            NEXT + UNDO
            if 'heard (finished): "stop"' in newest
            else "done"
            if "not sent yet" in newest
            else "wait"
        )

    s = play(scene, [STEP], then=slips)
    assert s.labels == ["Bar"]
    assert s.session.task is None
    assert "not sent yet" in s.heard_by_model()


def test_work_goes_on_if_the_stop_was_for_somebody_else():
    async def scene(s):
        await s.say("make a bar chart with a legend")
        s.show()
        await s.say("stop", utterance="u2")

    s = play(scene, [STEP, "ignore", NEXT, NEXT + "done"], obey=False, seconds=1)
    assert s.labels == ["Bar", "Legend"]


def test_a_step_after_the_stop_is_checked_as_always():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("never mind", utterance="u2")
        await s.say("only add a legend", utterance="u3")

    s = play(scene, then=by_words(chart=STEP, legend=NEXT, not_sent_yet=NEXT + "done"))
    assert s.labels[-1] == "Legend"
    assert s.check_model.asked


@pytest.mark.parametrize("text", ["stop", "never mind", "cancel that"])
def test_without_work_the_model_is_asked_too(text):
    """It may be about a film that plays."""

    async def scene(s):
        await s.say(text)

    s = play(scene, ['click 400 900 button "Pause"\n', "done"])
    assert s.labels == ["Pause"]
    assert len(play(scene, ["ignore"]).model.asked) == 1


def test_a_growing_stop_is_not_asked_about_twice():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("never", "never mind", utterance="u2", gap=0.02)

    s = play(scene, [STEP, "done"], obey=False, first=0.1)
    assert len(s.model.asked) <= 3
    assert s.session.task is None


def test_a_stop_ends_the_work_even_if_the_model_cannot_be_reached():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("stop", utterance="u2")

    s = play(scene, [STEP, *[ModelError("gone")] * 5], obey=False, seconds=60)
    assert s.session.task is None
    assert (len(s.actions), s.said) == (1, [])


# ---- Until the model has said what was meant -----------------------------------------------------


def by_words(otherwise="wait", **answers):
    """A model that answers the first of these words in the newest message. ``_`` stands for a space."""

    def answer(talk):
        newest = talk.messages[-1].text
        return next((said for word, said in answers.items() if word.replace("_", " ") in newest), otherwise)

    return answer


def goes_back_to_the_old_step(talk):
    """A slip: whatever is said after the stop, the first answers go on with the old request."""
    return NEXT if len(talk.messages) < 12 else "done"


@pytest.mark.parametrize("final", [True, False])
@pytest.mark.parametrize("chatter", ["did you eat yet Sam", "open the window please"])
def test_talk_after_a_stop_does_not_let_the_old_step_go_unasked(chatter, final):
    """No word decides that the person wants to go on. Only a step does that the model wrote twice since."""

    async def scene(s):
        await s.say("make a bar chart with a legend")
        await s.say("stop", utterance="u2", gap=0.03)
        await s.say(chatter, utterance="u3", gap=0.5, final=final)
        await s.say(chatter, utterance="u3", gap=0.1)

    s = play(scene, [STEP], then=goes_back_to_the_old_step, first=0.1)
    assert s.session.counters["held_after_halt"] in (1, 2)  # the first answer may not know the chatter yet


def test_an_ignore_for_later_words_says_nothing_about_the_stop():
    async def scene(s):
        await s.say("make a bar chart with a legend", gap=0.7)
        await s.say("stop", utterance="u2", gap=0.05)
        await s.say("did you eat yet Sam", utterance="u3")

    then = by_words(not_sent_yet="done", Sam="ignore\n" + NEXT, chart=STEP)
    s = play(scene, then=then, first=0.3, obey=False)
    assert s.session.counters["ignored"] == 1
    assert s.labels == ["Bar"]


def test_a_result_that_never_comes_is_told_also_after_a_stop():
    """The person has to know that it may have been sent."""

    async def scene(s):
        await s.say("send it to Bob")
        s.model._first = NEVER
        await s.say("stop", utterance="u2")

    then = by_words(Bob='click 850 900 button "Send"')
    s = play(scene, then=then, obey=False, seconds=9, stage=Lost, options=Options(result_dropped=2.0))
    assert [text.split(".")[0] for text in s.said] == ['I do not know whether I clicked "Send"'], s.said


def test_what_the_model_cannot_do_is_told_also_after_a_stop():
    async def scene(s):
        await s.say("open the orders")
        await asyncio.sleep(1)
        await s.say("cancel that", utterance="u2")

    def then(talk):
        asked = any("cancel that" in one.text for one in talk.messages)
        return 'fail "I cannot find the order."' if asked else by_words(orders=STEP)(talk)

    s = play(scene, then=then, seconds=9)
    assert s.said[-1] == "I cannot find the order."


def test_a_new_step_that_still_waits_is_not_lost_with_the_done_after_it():
    """The old step has not reported yet, so the new one waits for that."""

    async def scene(s):
        await s.say("open the orders")
        await s.say("cancel that", utterance="u2", gap=1)
        s.finish(s.actions[0]["id"], "cancelled")

    means = 'change "undo the order"'
    then = by_words(orders=STEP, not_sent_yet=UNDO + "done", request_changed=UNDO, cancel_that=means)
    s = play(scene, then=then, obey=False, stage=Lost)
    assert s.labels == ["Bar", "Undo the order"]


def test_giving_up_ends_the_request_also_while_the_person_uses_the_computer():
    async def scene(s):
        await s.say("make it a bar chart")
        s.session.control(m.Control(1, "takeover"))
        await s.say("never mind", utterance="u2")

    s = play(scene, [STEP], then="done", obey=False, seconds=3)
    assert s.session.task is None
