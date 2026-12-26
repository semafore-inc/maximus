"""Steps that work and change nothing on the screen, such as copying. The request ends once, and says so."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

COPY = "key cmd+c"
SWITCH = 'click 500 300 switch "Bluetooth"'
STILL = b"the same picture"


async def still(s, words="copy this", again=False):
    """The step works, and no newer picture comes, or one that looks the same."""
    s.obey = False
    s.show(STILL)
    await s.say(words)
    s.finish(s.actions[0]["id"], picture=False)
    if again:
        s.show(STILL)


@pytest.mark.parametrize(
    ("again", "end"),
    [
        (False, "I could not see whether that worked, so please check."),
        (True, "The screen shows no change, so please check."),
    ],
)
def test_copying_ends_once_and_claims_nothing(again, end):
    """Without a newer picture, not even that nothing has changed."""

    async def scene(s):
        await still(s, again=again)

    s = play(scene, [f'{COPY}\ndone "Copied."'], seconds=30)
    assert s.states[-1] == ("done", 1)
    assert s.said == [f"I pressed cmd+c. {end}"]
    assert len(s.model.asked) == 1
    assert len(s.actions) == 1
    assert s.check_model.asked == []


@pytest.mark.parametrize("again", [False, True])
def test_a_switch_is_not_clicked_a_second_time(again):
    async def scene(s):
        await still(s, "turn bluetooth on", again=again)

    s = play(scene, then=SWITCH, seconds=60)
    assert len(s.actions) == 1
    assert s.states[-1][0] == "asking"
    assert s.said == ['I clicked "Bluetooth", but I see no change. Shall I try something else?']
    assert len(s.model.asked) <= 7


def test_a_change_that_comes_a_little_later_is_checked_as_always():
    async def scene(s):
        await still(s, "make it a bar chart")
        await asyncio.sleep(2)
        s.show()

    s = play(scene, [f'{SWITCH}\ndone "It is on."'])
    assert s.said == ["It is on."]
    assert len(s.check_model.asked) == 1


def test_only_the_steps_that_changed_nothing_are_named():
    async def scene(s):
        s.obey = False
        await s.say("select all and copy it")
        for step, picture in zip(list(s.actions), (True, False), strict=True):
            s.finish(step["id"], picture=picture)
            await asyncio.sleep(0.1)

    s = play(scene, [f'key cmd+a\n{COPY}\ndone "Copied."'], seconds=10)
    assert s.said == ["I pressed cmd+c. I could not see whether that worked, so please check."]
    assert s.states[-1][0] == "done"


def test_a_step_that_did_not_work_before_it_is_not_passed_over():
    async def scene(s):
        s.obey = False
        await s.say("select all and copy it")
        for step, picture in zip(list(s.actions), (True, False), strict=True):
            s.finish(step["id"], picture=picture)
            await asyncio.sleep(0.1)

    s = play(scene, [f'key cmd+a\n{COPY}\ndone "Copied."', 'fail "I cannot select it."'],
             then_check='no a1 "nothing is selected"', seconds=10)  # fmt: skip
    assert s.said == ["I cannot select it."]


def test_what_was_typed_is_not_repeated():
    async def scene(s):
        await still(s, "write my number into the field")

    s = play(scene, ['type field "Phone" "555 0100"\ndone "Written."'])
    assert s.said == ['I typed into "Phone". I could not see whether that worked, so please check.']


def test_a_step_that_may_have_run_is_not_called_done():
    async def scene(s):
        s.obey = False
        await s.say("copy this")
        s.finish(s.actions[0]["id"], "unknown", picture=False)

    s = play(scene, [COPY], then='done "Copied."', seconds=60)
    assert s.states[-1][0] == "failed"
    assert "Copied." not in s.said


def test_new_words_come_before_that_end():
    async def scene(s):
        await still(s)
        await asyncio.sleep(2.9)
        await s.say("and open the mail", utterance="u2")

    s = play(scene, [f'{COPY}\ndone "Copied."', 'open "Mail"'], seconds=1)
    assert [a["kind"] for a in s.of(m.ACTION)] == ["key", "open_app"]
    assert s.said == []
