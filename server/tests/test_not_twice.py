"""One rule for clicks, keys and drags: the same step again only once the model saw what the first one did."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.lines import parse_line
from maximus_server.tasks import is_again, presses_again

STEPS = [
    'click 500 300 checkbox "Dark mode"\n',
    "key cmd+b\n",
    "key enter\n",
    'drag 100 100 800 800 image "Cat"\n',
    'type field "To" "Ana"\n',
]
SEND = 'click 700 700 button "Send"\n'


def step(line):
    return parse_line(line.strip()).action


async def moving(s, seconds):
    """A video plays, so that every picture differs from the last."""
    for _ in range(int(seconds / 0.25)):
        s.show()
        await asyncio.sleep(0.25)


@pytest.mark.parametrize("line", STEPS)
def test_once_more_at_most_without_new_words(line):
    async def scene(s):
        await s.say("make it so")
        await moving(s, 20)
        s.sent, s.asked = len(s.actions), len(s.model.asked)
        assert s.states[-1][0] == "asking"
        await s.say("yes once more", utterance="u2")

    s = play(scene, then=line, then_check="")
    assert s.sent == 2
    assert s.said[0].endswith(" 2 times. Shall I do it again?")
    assert s.asked <= 6  # nothing is asked while the person has to decide
    assert len(s.actions) > 2


@pytest.mark.parametrize("line", STEPS)
@pytest.mark.parametrize("seen", [False, True])
def test_not_before_the_model_saw_a_picture_from_after_the_first_one(line, seen):
    async def scene(s):
        s.obey = False
        await s.say("make it so")
        await moving(s, 3)
        assert len(s.actions) == 1  # no result yet, whatever moves on the screen
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(2)
        if seen:
            s.show()  # it may still be from before the program reacted
        await asyncio.sleep(0.9)
        assert len(s.actions) == 1

    s = play(scene, then=line, then_check="", seconds=2)
    assert len(s.actions) == 1 + seen


@pytest.mark.parametrize("line", STEPS)
def test_twice_in_one_answer_is_once_and_nothing_after_it_goes(line):
    async def scene(s):
        await s.say("make it so")

    s = play(scene, [line + line + 'click 9 9 button "Bold"\ndone'], then="done")
    assert len(s.actions) == 1
    assert len(s.model.asked) == 2


@pytest.mark.parametrize(
    "again", [SEND, SEND.replace("700 700", "100 100"), "key enter\n", "key cmd+enter\n"]
)
def test_a_send_button_and_return_are_one_step(again):
    """The device has asked the person before the first one. They said yes to one message."""

    async def scene(s):
        await s.say("send it")
        await moving(s, 20)

    s = play(scene, [SEND], then=again, then_check="")
    assert len(s.actions) == 1
    assert len(s.model.asked) < 10


def test_return_and_then_the_button():
    async def scene(s):
        s.obey = False
        await s.say("send it")
        await moving(s, 3)

    assert len(play(scene, ["key enter\n"], then=SEND).actions) == 1


def test_a_button_in_the_words_again_goes_out_again():
    async def scene(s):
        await s.say("send it", gap=2)
        await s.say("send it again", utterance="u2")

    assert play(scene, [SEND + "done"], then=SEND + "done").labels[:2] == ["Send", "Send"]


@pytest.mark.parametrize(
    "line", ["key down\n", "key tab\n", "key pagedown\n", "scroll 5 5 0 200\n", 'click 5 5 button "Next"\n']
)
def test_what_only_moves_on_may_come_several_times(line):
    async def scene(s):
        await s.say("three further please")

    s = play(scene, [line * 3 + "done"])
    assert len(s.actions) == 3
    assert len(s.model.asked) == 1
    at = [at for at, t, _ in s.events if t == m.ACTION]
    assert at[-1] - at[0] < 0.1


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        (SEND, 'click 10 10 button "Send"', True),
        (SEND, 'click 700 700 button "Undo"', False),  # what stands there now
        ('drag 1 1 500 5 slider "Size"', 'drag 500 5 900 5 slider "Size"', False),
        ('drag 1 1 500 5 slider "Size"', 'drag 480 5 500 5 slider "Size"', True),
        ("key cmd+b", "key cmd+i", False),
        ('type field "To" "Ana"', 'type field "Cc" "Ana"', False),
        ('open "Mail"', 'open "Mail"', True),
    ],
)
def test_what_is_the_same_step(a, b, same):
    assert is_again(step(a), step(b)) is same
    assert not presses_again(step(a), step(b))


def test_return_after_another_text_is_another_step():
    """Two messages in one answer. Nothing has to wait between them."""

    async def scene(s):
        await s.say("write both and send them")

    s = play(scene, ['type field "M" "hi"\nkey enter\n', 'type field "M" "bye"\nkey enter\ndone'])
    assert len(s.actions) == 4
    assert s.events[-1][0] < 5


def test_return_after_the_same_text_is_no_other_step():
    texts = 'type field "M" "hi"\nkey enter\n'

    async def scene(s):
        await s.say("write hi and send it")
        await moving(s, 30)

    s = play(scene, then=texts, then_check="", seconds=0)
    assert len(s.actions) == 2
    assert len(s.model.asked) < 10


@pytest.mark.parametrize(("field", "text"), [("Search", "red shoes"), ("Location", "news.example")])
def test_a_search_or_an_address_may_be_entered_once_more(field, text):
    async def scene(s):
        await s.say("find it")
        await moving(s, 10)

    s = play(scene, then=f'type field "{field}" "{text}"\nkey enter\n', then_check="", seconds=0)
    assert [a["kind"] for a in s.actions] == ["type", "key"] * 2
