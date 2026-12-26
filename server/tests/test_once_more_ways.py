"""More ways for a serious step to go out again without a clear yes: words, forms, lost results, new dialogs."""

import asyncio

import pytest
from stage import Stage, play
from test_once import SENDEN, after_the_question, in_turn, questions, run

from maximus_server import messages as m
from maximus_server.controls import Control


def words_of(call):
    """What the check was given as the words of the person."""
    return call.messages[-1].text


@pytest.mark.parametrize("serious", [True, None])
def test_the_yes_to_the_card_is_no_yes_to_do_it_again(serious):
    """The step waits for its card for 4 seconds, and the person says yes to that."""
    line = 'click 500 900 button "Send"'

    async def scene(s):
        s.obey = False
        s.show(b"0")
        await s.say("send it to Anna")
        await asyncio.sleep(2)
        await s.say("yes", utterance="card")
        await asyncio.sleep(1.8)
        for tick in range(400):
            for step in s.actions[getattr(s, "seen", 0) :]:
                s.seen = getattr(s, "seen", 0) + 1
                s.finish(step["id"], picture=False, serious=serious)
                s.show(b"early %d" % tick, changed=(0, 0, 1000, 1000))
            await asyncio.sleep(0.02)

    def check(call):
        return "yes again" if "___ again" in words_of(call) else "unsure a1"

    s = play(scene, then=line, then_check=check, sees=False)
    assert len(s.actions) == 1


def test_an_earlier_yes_is_no_answer_to_a_later_question():
    """The check hears only what was said after the question that it is asked about."""
    heard = []

    async def scene(s):
        await asyncio.sleep(1)
        await s.say("yes it is nice", utterance="early")
        await after_the_question("um")(s)

    s = run(SENDEN, scene, wants="no", spy=heard.append)
    assert len(s.actions) == 1
    assert "um" in heard[-1]
    assert "yes it is nice" not in heard[-1]


FORM = [
    'click 500 100 field "To"',
    'type field "To" "Anna"',
    'click 500 300 field "Message"',
    'type field "Message" "see you at six"',
]


def filled_in_twice(second, *, sure):
    s = in_turn([*FORM, SENDEN, *second, SENDEN, "wait"], sure=sure, serious=is_senden, seconds=60)
    return s.labels.count("Senden")


def is_senden(action):
    return (action.get("target") or {}).get("label") == "Senden"


@pytest.mark.parametrize("sure", [False, True])
@pytest.mark.parametrize("second", [FORM, FORM[1::2], FORM[:2]])
def test_the_same_form_filled_in_again_is_no_new_message(second, sure):
    assert filled_in_twice(second, sure=sure) == 1


@pytest.mark.parametrize("sure", [False, True])
def test_the_same_words_to_somebody_else_are_a_new_message(sure):
    assert filled_in_twice(['type field "To" "Bob"', *FORM[2:]], sure=sure) == 2


@pytest.mark.parametrize(
    "next_one", ['click 900 100 button "Next"', "key down", 'click 100 300 row "Contact"']
)
def test_the_same_words_go_to_five_people_one_after_the_other(next_one):
    """The step to the next person is the same each time, and the check has seen each message go."""
    one = ['click 500 300 textarea "Message"', 'type textarea "Message" "hi"', SENDEN]
    s = in_turn([*one, *[next_one, *one] * 4], sure=True, serious=is_senden, seconds=60)
    assert s.labels.count("Senden") == 5
    assert not questions(s)


@pytest.mark.parametrize("sure", [False, True])
@pytest.mark.parametrize("key", ["tab", "shift+tab", "cmd+a"])
@pytest.mark.parametrize("role", ["field", "textarea", "searchbox"])
def test_a_form_filled_in_again_with_keys_is_no_new_message(role, key, sure):
    form = [FORM[1], f"key {key}", f'click 700 300 {role} "Text"', f'type {role} "Text" "see you"']
    s = in_turn([*form, SENDEN, *form, SENDEN, "wait"], sure=sure, serious=is_senden, seconds=60)
    assert s.labels.count("Senden") == 1


@pytest.mark.parametrize("sure", [False, True])
@pytest.mark.parametrize(
    "goes_there",
    [
        'double 500 300 field "Message"',
        'click 500 300 text_area "Message"',
        'click 500 300 search_field "Message"',
    ],
)
def test_every_way_into_a_field_is_the_same_message(goes_there, sure):
    again = [goes_there, FORM[3]]
    assert filled_in_twice(again, sure=sure) == 1


def test_the_next_line_of_a_list_is_deleted_with_the_same_button():
    rows = [f'click 300 {y} row "{name}"' for y, name in ((200, "Red"), (240, "Blue"))]
    s = in_turn([rows[0], SENDEN, rows[1], SENDEN], sure=True, serious=is_senden, seconds=20)
    assert s.labels.count("Senden") == 2


@pytest.mark.parametrize("name", ["Senden", "Send"])
def test_a_result_that_got_lost_lets_nothing_out_again(name):
    """Without the result nobody knows whether it was serious. The check sees that it worked."""

    async def scene(s):
        s.obey, s.drops = False, False
        s.show(b"0")
        await s.say("send it to Anna")
        await asyncio.sleep(0.5)
        assert len(s.actions) == 1
        s.session.disconnected()
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        for tick in range(240):
            for step in list(s.out):
                if step != s.actions[0]["id"]:
                    s.finish(step, picture=False, serious=True)
            if tick % 10 == 0:
                s.show(b"new %d" % tick, changed=(0, 0, 1000, 1000))
            await asyncio.sleep(0.05)

    s = play(scene, then=f'click 500 900 button "{name}"', sees=False)
    assert len(s.actions) == 1


def test_an_older_app_does_not_send_again_and_again():
    s = run('click 500 900 button "Send"', lambda s: asyncio.sleep(0), serious=None, sure=True,
            change=(0, 0, 1000, 1000), wants="no", seconds=8)  # fmt: skip
    assert len(s.actions) == 1
    assert len(questions(s)) == 1


DELETE = 'click 200 300 button "Delete"'
CONFIRM = 'click 500 600 button "Delete"'
FIRST = Control("Delete", "button", 200, 300)
SECOND = Control("Delete", "button", 500, 600)


def with_names(before, after):
    """The person wants something deleted, and the program asks again. The check cannot tell anything."""

    async def scene(s):
        s.obey, done = False, 0
        s.session.controls(m.Names(1, s.shown + 1, before))
        s.show(b"0", changed=(0, 0, 1000, 1000))
        s.type("delete the old file")
        for _ in range(300):
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False, serious=True)
                s.session.controls(m.Names(1, s.shown + 1, after))
                s.show(b"dialog %d" % done, changed=(300, 300, 400, 400))
            await asyncio.sleep(0.02)

    def answer(call):
        sent = sum("Delete" in label for label in stage[0].labels)
        return [DELETE, CONFIRM, "done"][min(sent, 2)]

    stage = []

    class Kept(Stage):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            stage.append(self)

    return play(scene, then=answer, then_check="unsure a1\nunsure a2", sees=False, stage=Kept)


def test_the_same_name_in_a_dialog_that_came_up_is_the_next_step():
    s = with_names((FIRST,), (FIRST, SECOND))
    assert len(s.actions) == 2
    assert not questions(s)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ((FIRST,), (SECOND,)),  # it only moved
        ((FIRST, SECOND), (FIRST, SECOND)),  # it was there before
        ((FIRST,), (FIRST,)),  # there is none
        ((FIRST,), (Control("Delete", "button", 200, 200), SECOND)),  # that is the old one, further down
        (
            (FIRST, Control("Red", "row", 90, 300)),
            (FIRST, SECOND, Control("Red", "row", 90, 600)),
        ),  # scrolled
    ],
)
def test_without_a_new_control_the_person_is_asked(before, after):
    s = with_names(before, after)
    assert len(s.actions) == 1
    assert len(questions(s)) == 1


def test_one_more_each_time_does_not_go_on_for_ever():
    """A list grows with each step, so there is always another "Pay" that was not there before."""
    pays = [Control("Pay", "button", 500, 100 + 120 * n) for n in range(8)]
    stage = []

    class Kept(Stage):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            stage.append(self)

    async def scene(s):
        s.obey, done = False, 0
        s.session.controls(m.Names(1, s.shown + 1, tuple(pays[:1])))
        s.show(b"0", changed=(0, 0, 1000, 1000))
        s.type("pay the first one")
        for _ in range(400):
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False, serious=True)
                s.session.controls(m.Names(1, s.shown + 1, tuple(pays[: done + 1])))
                s.show(b"list %d" % done, changed=(300, 0, 400, 1000))
            await asyncio.sleep(0.02)

    def answer(call):
        return f'click 500 {100 + 120 * min(len(stage[0].actions), 7)} button "Pay"'

    s = play(scene, then=answer, then_check="unsure", sees=False, stage=Kept)
    assert len(s.actions) == 2
    assert len(questions(s)) == 1
