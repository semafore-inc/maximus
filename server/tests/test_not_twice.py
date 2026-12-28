"""One rule for all steps: as often as the task needs, but not again if the one before did nothing."""

import asyncio

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.lines import parse_line
from maximus_server.tasks import is_again, only_selects, same_place

STEPS = [
    'click 500 300 checkbox "Dark mode"\n',
    "key cmd+b\n",
    "key enter\n",
    'drag 100 100 800 800 image "Cat"\n',
    'type field "To" "Ana"\n',
]
PLUS = 'click 500 300 button "+"\n'
SEND = 'click 700 700 button "Send"\n'


def step(line):
    return parse_line(line.strip()).action


async def moving(s, seconds):
    """A video plays in a corner, so that every picture differs from the last. It is not close to any step."""
    for _ in range(int(seconds / 0.25)):
        s.show(changed=(0, 960, 40, 40))
        await asyncio.sleep(0.25)


def steps_with(line, effect, *, seconds=20, check=""):
    """How often a step goes out that the model writes again and again, with this ``effect`` on the screen."""

    async def scene(s):
        s.obey = False
        await s.say("make it so")
        for _ in range(int(seconds / 0.1)):
            for name in list(s.out):
                s.finish(name, picture=False)
                effect(s)
            await asyncio.sleep(0.1)
        s.sent, s.asked = len(s.actions), len(s.model.asked)

    return play(scene, then=line, then_check=check, seconds=0)


@pytest.mark.parametrize("line", STEPS)
def test_as_often_as_needed_if_the_one_before_had_an_effect(line):
    """Counters, checkboxes, five times undo, a letter in many fields: the task says how often, no limit does."""
    yes = "\n".join(f"yes a{n}" for n in range(1, 200))
    s = steps_with(line, lambda s: s.show(changed=(450, 250, 100, 100)), check=yes, seconds=3)
    assert s.sent > 4
    assert s.said == []


def test_a_click_that_shows_waits_only_for_the_check():
    """The answer waits for it, so the model is not asked a second time with the same picture."""
    yes = "\n".join(f"yes a{n}" for n in range(1, 200))
    s = steps_with(PLUS, lambda s: s.show(changed=(480, 280, 40, 40)), check=yes, seconds=2)
    assert s.sent > 5
    assert len(s.model.asked) <= s.sent + 1


#: One more of these would do it twice, so it waits while nobody knows what the first one did.
DOUBLES = [line for line in STEPS if not line.startswith("drag")]


@pytest.mark.parametrize("line", STEPS)
def test_not_again_and_again_without_an_effect(line):
    """Only a video moved. A step that would do it twice goes out once, another one twice. Then the person decides."""

    async def scene(s):
        s.obey = False
        await s.say("make it so")
        for _ in range(80):
            for name in list(s.out):
                s.finish(name, picture=False)
            await moving(s, 0.25)
        s.sent, s.asked = len(s.actions), len(s.model.asked)
        assert s.states[-1][0] == "asking"
        await s.say("yes once more", utterance="u2")

    s = play(scene, then=line, then_check="yes again")
    once = line in DOUBLES
    assert s.sent == (1 if once else 2)
    asks = (
        ", but I cannot see whether it worked. Shall I do it again?"
        if once
        else " 2 times. Shall I do it again?"
    )
    assert s.said[0].endswith(asks)
    assert s.asked <= 7  # nothing is asked while the person has to decide
    assert len(s.actions) > s.sent


@pytest.mark.parametrize("line", [line for line in STEPS if not line.startswith("key")])
def test_not_before_the_program_had_its_time(line):
    async def scene(s):
        s.obey = False
        await s.say("make it so")
        await moving(s, 3)
        assert len(s.actions) == 1  # no result yet, whatever moves on the screen
        s.finish(s.actions[0]["id"], picture=False)
        await moving(s, 2.75)
        assert len(s.actions) == 1

    assert len(play(scene, then=line, then_check="", seconds=2).actions) >= 1


@pytest.mark.parametrize("line", STEPS)
def test_not_before_the_model_saw_a_picture_from_after_the_first_one(line):
    async def scene(s):
        s.obey = False
        await s.say("make it so")
        await asyncio.sleep(0.2)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(5)

    assert len(play(scene, then=line, then_check="", seconds=1).actions) == 1


@pytest.mark.parametrize("line", [line for line in STEPS if not line.startswith("key")])
def test_twice_in_one_answer_is_once_and_nothing_after_it_goes(line):
    async def scene(s):
        await s.say("make it so")

    s = play(scene, [line + line + 'click 9 9 button "Bold"\ndone'], then="done")
    assert len(s.actions) == 1
    assert len(s.model.asked) == 2


@pytest.mark.parametrize("line", ["key down\n", "key cmd+z\n", "key cmd+plus\n", "scroll 5 5 0 200\n"])
def test_keys_and_scrolls_may_come_several_times_in_one_answer(line):
    async def scene(s):
        await s.say("three times please")

    s = play(scene, ["mode do\n" + line * 3 + "done"])
    assert len(s.actions) == 3
    assert len(s.model.asked) == 1
    at = [at for at, t, _ in s.events if t == m.ACTION]
    assert at[-1] - at[0] < 0.1


def test_three_buttons_of_one_name_are_three_steps():
    async def scene(s):
        await s.say("remove these three")

    lines = "".join(f'click 800 {y} button "Remove"\n' for y in (200, 300, 400))
    s = play(scene, [lines + "done"])
    assert s.labels == ["Remove"] * 3
    assert len(s.model.asked) == 1


def test_the_same_key_after_a_click_is_another_step():
    async def scene(s):
        await s.say("paste it into all three")

    lines = [f'click 100 {y} cell "Empty"\n' for y in (200, 300, 400)]
    s = play(scene, [part for line in lines for part in (line, "key cmd+v\n")], then="done")
    assert s.labels == ["Empty", "key"] * 3
    assert s.events[-1][0] < 4


@pytest.mark.parametrize("app", ["Notes", "Mail"])
def test_the_same_click_after_opening_an_app_is_another_step(app):
    async def scene(s):
        await s.say("a new one in each")

    new = 'click 100 100 button "New"\n'
    s = play(scene, ["mode do\n" + new, f'open "{app}"\n' + new + "done"])
    assert s.labels == ["New", "open_app", "New"]


@pytest.mark.parametrize(
    ("a", "b", "label", "place"),
    [
        (SEND, 'click 10 10 button "Send"', True, False),
        (SEND, 'click 705 700 button "Send"', True, True),
        (SEND, 'click 700 700 button "Undo"', False, False),  # what stands there now
        ('drag 1 1 500 5 slider "Size"', 'drag 500 5 900 5 slider "Size"', False, False),
        ('drag 480 5 500 5 slider "Size"', 'drag 485 5 500 5 slider "Size"', True, True),
        ("key cmd+b", "key cmd+i", False, False),
        ("key cmd+b", "key cmd+b", True, True),
        ('type field "To" "Ana"', 'type field "Cc" "Ana"', False, False),
        ('open "Mail"', 'open "Mail"', True, True),
    ],
)
def test_what_is_the_same_step(a, b, label, place):
    assert is_again(step(a), step(b)) is label
    assert same_place(step(a), step(b)) is place


@pytest.mark.parametrize(
    ("line", "alone"),
    [
        ("key cmd+right", True),
        ("key cmd+shift+left", True),
        ("key cmd+a", True),
        ("key tab", True),
        ("key ctrl+right", False),  # another space
        ("key cmd+v", False),
        ("key delete", False),
        ("key enter", False),
        ('click 5 5 button "OK"', False),
    ],
)
def test_which_keys_only_move_or_select(line, alone):
    assert only_selects(step(line)) is alone


def test_keys_that_select_go_out_together_with_the_click():
    async def scene(s):
        await s.say("replace the second line with hello")

    lines = 'click 300 300 text "Dear Mina"\nkey cmd+right\nkey cmd+shift+left\ntype field "Letter" "hello"\n'
    s = play(scene, [lines + "done"])
    assert len(s.actions) == 4
    assert len(s.model.asked) == 1


def test_return_after_another_text_is_another_step():
    """Two messages in one answer each. Nothing has to wait between them."""

    async def scene(s):
        await s.say("write both and send them")

    s = play(scene, ['type field "M" "hi"\nkey enter\n', 'type field "M" "bye"\nkey enter\ndone'])
    assert len(s.actions) == 4
    assert s.events[-1][0] < 5


class Near(Stage):
    """Each click changes something close to it, and the pictures say where."""

    def show(self, data=None, *, changed=None):
        x, y = (self.actions[-1].get("x", 0), self.actions[-1].get("y", 0)) if self.actions else (0, 0)
        super().show(data, changed=changed or (max(0, x - 10), max(0, y - 10), 20, 20))


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("other", ["key tab\n", 'click 100 700 button "Other"\n'])
def test_two_dead_steps_in_turns_do_not_go_on_for_ever(other, known):
    """Only a clock moves. That is no effect of the one, which would make the other free again."""

    async def scene(s):
        s.obey = False
        await s.say("make it so")
        for _ in range(150):
            for name in list(s.out):
                s.finish(name, picture=False)
                s.show(changed=(960, 0, 40, 20) if known else None)
            await asyncio.sleep(0.1)

    noes = "\n".join(f"no a{n}" for n in range(1, 99))
    s = play(scene, [PLUS, other] * 50, then="wait", then_check=noes)
    assert s.labels.count("+") <= 4
    assert s.states[-1][0] in ("asking", "failed", "done")


def test_a_step_is_free_again_after_another_one_with_an_effect():
    """ "Open", "Back", another row and "Open" again. "Back" undid the first one, so no picture shows it any more."""

    async def scene(s):
        await s.say("open the second file, no, the other one")
        await asyncio.sleep(4)

    row, open_ = 'click 300 {} row "File {}"\n', 'click 900 900 button "Open"\n'
    script = [row.format(200, 1), open_, 'click 50 50 button "Back"\n', row.format(300, 2), open_]
    s = play(
        scene, script, stage=Near, then="done", then_check="no a2\nyes a1\nyes a3\nyes a4\nyes a5\nyes goal"
    )
    assert s.labels == ["File 1", "Open", "Back", "File 2", "Open"]
    assert s.states[-1][0] == "done"
    assert not any("did not work" in one.text for one in s.model.asked[-1].messages)
    assert [at for at, t, _ in s.events if t == m.ACTION][-1] < 3
