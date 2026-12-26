"""A step ran and the screen looks as before: the model hears it, and the same step does not go out again."""

import asyncio
from functools import partial

import pytest
from stage import play

from maximus_server.lines import parse_line
from maximus_server.tasks import hits_the_same, may_not_show

STILL = "ran, but nothing shows yet"
SAVE = 'click 800 900 button "Apply"\n'
PLAY = 'click 500 500 button "Play"\n'


def told(s):
    return "\n".join(question.messages[-1].text for question in s.model.asked)


def work(answers, *, shows=lambda n: False, sends=True, late=None, seconds=12, then="wait", first=0.05):
    """The step with number ``n`` changes the screen if ``shows(n)``. ``late``: so long after the first one."""

    async def scene(s):
        s.obey = False
        s.show(b"0")
        s.type("apply the changes")
        looks, done = 0, 0
        for _ in range(seconds * 20):
            await asyncio.sleep(0.05)
            while done < len(s.actions):
                done += 1
                s.finish(s.actions[done - 1]["id"], picture=False)
                await asyncio.sleep(0.05)
                looks += shows(done)
                if sends:
                    s.show(b"%d" % looks)
                if late is not None and done == 1:
                    asyncio.get_running_loop().call_later(late, s.show, b"late")

    return play(scene, answers, then=then, sees=False, first=first)


@pytest.mark.parametrize("sends", [True, False])
def test_the_model_hears_that_nothing_changed_and_takes_another_way(sends):
    s = work([SAVE, SAVE, "key cmd+s\n"], shows=lambda n: n == 2, sends=sends)
    assert s.labels == ["Apply", "key"]
    assert told(s).count(f"a1 {STILL}") == 1
    assert "Otherwise take another way: a key, the menu, scrolling or another control" in told(s)


def test_a_step_that_shows_is_not_talked_about():
    s = work([SAVE, "key cmd+s\n"], shows=lambda n: True)
    assert STILL not in told(s)


def test_the_same_step_does_not_go_out_again_and_then_the_person_is_asked():
    s = work([SAVE] * 9, then=SAVE, seconds=20)
    assert s.labels == ["Apply"]
    assert 'not sent again: click "Apply" is done, but nothing shows. If it may have sent' in told(s)
    assert "look at the request afresh" in told(s)
    assert s.said == ['I clicked "Apply", but I see no change. Shall I try something else?']


def test_another_name_for_the_same_place_is_the_same_step():
    s = work([SAVE, SAVE.replace("Apply", "Apply changes"), "key cmd+s\n"], shows=lambda n: n == 2)
    assert s.labels == ["Apply", "key"]


def test_a_slow_program_is_not_clicked_twice():
    s = work([SAVE, SAVE], late=1.8)
    assert s.labels == ["Apply"]
    assert "The program may need a moment to show it" in told(s)


def test_copying_may_not_show_and_the_work_goes_on():
    copy = "key cmd+c\n"
    s = work([copy, copy, copy, 'click 700 300 field "Notes"\n'], shows=lambda n: n == 2)
    assert s.labels == ["key", "Notes"]
    assert STILL not in told(s)
    assert "is done, but it need not show on the screen. Go on" in told(s)


@pytest.mark.parametrize("name", ["Send", "Senden", "Bezahlen", "Transfer", "Book now", "Next"])
def test_every_step_gets_the_same_warning(name):
    """No list of words can know in every language what sends or pays."""
    s = work([f'click 800 900 button "{name}"\n'], seconds=5)
    warning = "If it may have sent, paid, saved or copied something, do not do that again in any way."
    assert f"a1 {STILL}. {warning} Otherwise take another way" in told(s)


@pytest.mark.parametrize("first", [0.1, 1.6, 4])
def test_steps_that_need_not_show_do_not_end_the_work(first):
    """Nothing on the screen tells that these worked. Each is another one, so none of them missed."""
    names = ["Copy link", "Mute", "Bookmark", "Follow", "Like"]
    lines = [f'click {100 + 150 * n} 500 button "{name}"\n' for n, name in enumerate(names)]
    s = work([*lines, "done\n"], first=first, seconds=30)
    assert s.labels == names
    assert not any("Shall I" in one for one in s.said)
    assert "look at the request afresh" not in told(s)


@pytest.mark.parametrize("shows", [0.3, 0.9, 2])
@pytest.mark.parametrize("first", [0.1, 0.4, 1.6])
def test_a_step_that_was_not_sent_is_not_called_done(first, shows):
    """The button is "Pause" once it plays. The model believes whatever it is told."""
    pause = PLAY.replace("Play", "Pause")

    def answer(call):
        heard = "\n".join(part for one in call.messages for part in one.parts if isinstance(part, str))
        seen = [part.data for one in call.messages for part in one.parts if hasattr(part, "data")]
        if seen[-1].startswith(b"2") or 'click "Pause" is done' in heard:
            return "done"
        return pause if "a1 done" in heard else PLAY

    async def scene(s):
        s.obey, done, shown = False, 0, 0
        s.show(b"0")
        s.type("play it and stop it again")
        for _ in range(1500):
            for action in s.actions[done:]:
                done, shown = done + 1, 1 if action["target"]["label"] == "Play" else 2
                s.finish(action["id"], picture=False)
                there = (480, 480, 40, 40)
                asyncio.get_running_loop().call_later(shows, partial(s.show, b"%d" % shown, changed=there))
            await asyncio.sleep(0.02)

    s = play(scene, then=answer, first=first, sees=False)
    assert s.labels == ["Play", "Pause"]


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ('click 100 100 button "A"', 'click 104 98 button "B"', True),
        ('click 100 100 button "A"', 'click 160 100 button "A"', False),
        ('click 100 100 button "A"', 'double 100 100 button "A"', False),
        ("key enter", "key enter", False),
        ("scroll 100 100 0 300", "scroll 100 100 0 300", False),
    ],
)
def test_which_clicks_go_to_the_same_place(one, other, same):
    assert hits_the_same(parse_line(one).action, parse_line(other).action) is same


def test_what_may_work_and_not_show():
    for line in ("key cmd+s", 'click 1 1 field "Name"', 'open "Notes"'):
        assert may_not_show(parse_line(line).action)
    for line in ("key right", 'click 1 1 button "Name"', 'type field "Name" "Vera"', "scroll 1 1 0 300"):
        assert not may_not_show(parse_line(line).action)


def test_a_slow_program_is_not_called_useless_too_early():
    """It takes two seconds. Until then the model hears nothing that would make it do the same another way."""
    s = work([SAVE, "wait"], late=1.9)
    assert STILL not in told(s)


def test_a_click_that_missed_may_still_aim_a_little_beside():
    s = work([SAVE, SAVE.replace("900", "912"), SAVE.replace("900", "912")], shows=lambda n: n == 2)
    assert s.labels == ["Apply", "Apply"]


def test_the_warning_not_to_send_again_comes_at_once():
    s = work(['click 800 900 button "Send"\n', "wait"], seconds=2)
    assert "do not do that again in any way" in told(s)


def test_a_new_step_after_a_repeat_does_not_wait_for_it():
    """The model repeats a step that the picture does not show yet, and goes on. Only the repeat is left out."""
    s = work([SAVE, SAVE + "key cmd+s\n"], late=2, seconds=1)
    assert s.labels == ["Apply", "key"]


@pytest.mark.parametrize("moves", [True, False])
def test_a_screen_that_stands_still_may_be_what_the_step_did(moves):
    """ "Stop" works, and the counter stands still. The model must not hear that it was of no use."""

    async def scene(s):
        s.obey = False
        for n in range(6):
            s.show(b"%d" % (n if moves else 0))
            await asyncio.sleep(0.8)
        s.type("stop the counter")
        await asyncio.sleep(0.5)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(0.05)
        s.show(b"5" if moves else b"0")
        await asyncio.sleep(12)

    s = play(scene, then='click 500 500 button "Stop"\n', sees=False)
    assert s.labels == ["Stop"]
    assert ("stands still now, so this may be what the step did" in told(s)) is moves
    assert ("take another way" in told(s)) is not moves
