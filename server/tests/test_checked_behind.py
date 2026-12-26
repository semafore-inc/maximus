"""The person hears at once what was done. That it worked is said only once somebody has looked."""

import asyncio

import pytest
from stage import play

BAR = 'click 500 300 button "Bar"\n'
DID = 'I clicked "Bar". I am checking whether that worked.'
NOT_YET = "That is not finished yet, so I am going on."
UNSEEN = "I cannot see yet that it worked, so I am looking again."


async def chart(s):
    await s.say("make it a bar chart")


def test_what_was_done_comes_first_and_the_reply_after_the_check():
    s = play(chart, [BAR + 'done "Your chart has bars now."'], seconds=9)
    assert s.every_reply == [DID, "Your chart has bars now."]
    assert s.states[-1][0] == "done"


def test_nothing_is_claimed_while_the_check_is_out():
    s = play(chart, [BAR + 'done "Your chart has bars now."', "wait"], ["no goal"], then_check="no goal", seconds=9)  # fmt: skip
    assert "Your chart has bars now." not in s.every_reply


@pytest.mark.parametrize(("found", "text"), [(["no goal"], NOT_YET), (["unsure goal"], UNSEEN), (["no a1\nno goal"] * 2, NOT_YET)])  # fmt: skip
def test_if_it_is_not_done_the_person_hears_that_and_the_work_goes_on(found, text):
    answers = [BAR + 'done "Bars."', 'click 9 9 button "Again"\ndone "Bars now."']
    s = play(chart, answers, found, seconds=20)
    assert s.every_reply[:2] == [DID, text]
    assert s.every_reply[-1] == "Bars now."
    assert s.labels == ["Bar", "Again"]
    assert s.states[-1][0] == "done"


def test_the_last_words_are_never_those_of_an_open_check():
    s = play(chart, [BAR + 'done "Bars."', 'click 9 9 button "Again"\ndone'], ["no goal"], seconds=20)
    assert s.every_reply == [DID, NOT_YET, "Done."]


def test_without_a_reply_there_is_nothing_to_say_early():
    assert play(chart, [BAR + "done"], seconds=9).every_reply == []


def test_only_the_last_steps_are_named():
    many = "".join(f'click {n} {n} button "B{n}"\n' for n in range(1, 6))
    first = play(chart, [many + 'done "All."'], seconds=30).every_reply[0]
    assert first.startswith('I clicked "B3", clicked "B4" and clicked "B5".')


@pytest.mark.parametrize("typed", [True, False])
def test_a_new_request_does_not_wait_for_the_check_of_the_last_one(typed):
    """The check takes 5 seconds here. The next request is asked about, and its step goes out, at once."""

    async def scene(s):
        s.check_model._first = 5.0
        await chart(s)
        await asyncio.sleep(1.5)  # it was told what was done, and the check is under way
        assert s.every_reply == [DID]
        s.began = asyncio.get_running_loop().time()
        if typed:
            s.type("now open the report")
        else:
            await s.say("now open the report", utterance="u2", gap=0.0)

    answers = [BAR + 'done "Bars."', 'click 9 9 button "Report"\ndone "Here it is."']
    s = play(scene, answers, seconds=20)
    sent = [
        at for at, topic, data in s.events if topic == "maximus.action" and data["id"] == s.actions[1]["id"]
    ]
    assert s.labels == ["Bar", "Report"]
    assert sent[0] - s.began < 0.6
    assert s.states[-1][0] == "done"
