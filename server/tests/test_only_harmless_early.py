"""From a sentence that is still open, only steps start that change nothing. No list of words decides which."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.controls import Control
from maximus_server.harmless import only_moves_around
from maximus_server.lines import parse_line

HARMLESS = [
    "scroll 500 500 0 -300",
    'open "Notes"',
    'click 100 200 row "Downloads"',
    'click 100 200 tab "Sent"',
    'click 100 200 cell "B4"',
    'click 100 200 text_field "Search"',
    'click 100 200 search_field "Find"',
    'click 100 200 menu_bar_item "File"',
    'click 100 200 pop_up_button "Font"',
    'point 100 100 "Here"',
]
WAITS = [
    'click 100 200 button "Transfer"',
    'click 100 200 button "Confirm"',
    'click 100 200 button "Book now"',
    'click 100 200 button "Überweisen"',
    'click 100 200 button "Kaldır"',
    'click 100 200 button "送信"',
    'click 100 200 button "Bar"',
    'click 100 200 link "Abmelden"',
    'click 100 200 menu_item "Move to Bin"',
    'click 100 200 checkbox "Wi-Fi"',
    'click 100 200 image "Photo"',
    'click 100 200 thing "Whatever"',
    'double 100 200 row "Installer"',
    'right 100 200 row "Invoice"',
    'drag 100 200 300 400 row "Invoice"',
    'type field "Name" "Ada"',
    'click 100 200 text "Buy now"',
    'click 100 200 label "Wi-Fi"',
    "key down",  # it may be on a slider
    "key tab",
    "key pagedown",
    "key enter",
    "key space",
    "key delete",
    "key cmd+down",
    "key ctrl+right",
    "key cmd+s",
    "key a",
]


def action(line):
    found = parse_line(line).action
    assert found is not None, line
    return found


@pytest.mark.parametrize("line", HARMLESS)
def test_what_only_moves_around_may_start_early(line):
    assert only_moves_around(action(line))


@pytest.mark.parametrize("line", WAITS)
def test_everything_else_waits(line):
    assert not only_moves_around(action(line))


def steps_before_the_end(line):
    async def scene(s):
        await s.say("please do this", gap=0.3, final=False)
        await asyncio.sleep(1)
        s.early = len(s.actions)
        await s.say("please do this now", gap=0.1)

    return play(scene, then=lambda talk: line if len(s_wrote(talk)) == 0 else "done", first=0.1, seconds=6)


def s_wrote(talk):
    return [one for one in talk.messages if one.role == "assistant" and one.text not in ("wait", "done")]


@pytest.mark.parametrize("line", ['open "Notes"', 'click 100 200 row "Downloads"'])
def test_a_harmless_step_runs_while_the_person_still_speaks(line):
    s = steps_before_the_end(line)
    assert (s.early, len(s.actions)) == (1, 1)
    assert s.actions[0]["from_partial"] is True


@pytest.mark.parametrize("line", ['click 100 200 button "Transfer"', 'click 100 200 button "送信"'])
def test_a_button_waits_for_the_end_of_the_sentence_whatever_it_is_called(line):
    assert steps_before_the_end(line).early == 0


def test_a_button_that_waited_goes_out_once_the_sentence_is_over():
    async def scene(s):
        await s.say("turn it on", gap=0.3, final=False)
        await asyncio.sleep(1)
        s.early = len(s.actions)
        await s.say("turn it on", gap=0)

    s = play(scene, ['click 100 200 button "Ein"', "done"], first=0.1, seconds=4)
    assert (s.early, s.labels) == (0, ["Ein"])
    assert s.actions[0]["from_partial"] is False


# ---- what the model calls a control, and what it is ------------------------------------------------


@pytest.mark.parametrize("called", ["row", "tab", "cell", "menu_bar_item"])
@pytest.mark.parametrize("x", [100, 300])
def test_a_button_waits_although_the_model_calls_it_something_else(called, x):
    """The list of the picture knows better. The one of that name counts, and the one at that place."""
    controls = (Control("Abmelden", "button", 100, 200), Control("Bar", "link", 300, 200))
    assert only_moves_around(action(f'click {x} 200 {called} "Abmelden"'))
    assert not only_moves_around(action(f'click {x} 200 {called} "Abmelden"'), controls)


def test_a_button_of_that_name_somewhere_else_does_not_hold_a_row():
    controls = (Control("Downloads", "outline row", 100, 200), Control("Downloads", "button", 800, 900))
    assert only_moves_around(action('click 104 203 row "Downloads"'), controls)


@pytest.mark.parametrize(
    "controls",
    [
        (Control("Sign out", "button", 100, 200),),  # so wide that the click is still on it
        (Control("Downloads", "row", 700, 800),),
        (Control("", "button", 100, 200),),
        (),  # a list has every control of its picture, so there is none
    ],
)
def test_a_click_on_nothing_that_the_list_knows_waits(controls):
    """Neither its name nor its place is in the list. Then only the model's word is left, and it may be wrong."""
    row = action('click 140 200 row "Log off"')
    assert not only_moves_around(row, controls)
    assert only_moves_around(row, None), "without a list, there is nothing to compare"


def test_a_row_of_that_name_counts_although_its_middle_is_far_away():
    controls = (Control("Downloads", "outline row", 500, 200),)
    assert only_moves_around(action('click 140 200 row "Downloads"'), controls)


def test_what_goes_to_no_control_needs_none_in_the_list():
    assert all(only_moves_around(action(line), ()) for line in ('open "Notes"', "scroll 5 5 0 100"))


@pytest.mark.parametrize("there", [("Abmelden", 100), ("Sign out", 60)])
def test_the_list_of_the_picture_decides_in_the_session(there):
    name, x = there

    async def scene(s):
        there = {"label": name, "role": "button", "x": x, "y": 200}
        s.session.controls(m.parse_names({"v": 1, "epoch": 1, "frame": 1, "controls": [there]}))
        await s.say("please do this", gap=0.3, final=False)
        await asyncio.sleep(1)
        s.early = len(s.actions)
        await s.say("please do this now", gap=0.1)

    s = play(scene, ['click 100 200 row "Abmelden"'], then="done", first=0.1, seconds=6)
    assert s.early == 0


# ---- another voice in the room ---------------------------------------------------------------------

NAMES = ("One", "Two", "Three", "Four")


def beside_a_television(ask, *, first=0.2, gap=0.5):
    """Four buttons, one after another. Returns when each was pressed after the request was made."""
    stages = []

    async def scene(s):
        stages.append(s)
        s.asked_at = asyncio.get_running_loop().time()
        await ask(s)
        for count in range(2, int(20 / gap)):
            await s.say("and in other news" + " so" * count, utterance="tv", gap=gap, final=False)

    def then(talk):
        news = [one for one in talk.messages if one.role == "user"][-1].text
        left = [n for n, name in enumerate(NAMES) if name not in stages[0].labels]
        step = f'click {100 + 100 * left[0]} 200 button "{NAMES[left[0]]}"' if left else "done"
        return f"ignore\n{step}" if "in other news" in news else step

    s = play(scene, then=then, first=first, seconds=1)
    assert s.labels == list(NAMES)
    assert not any(one["from_partial"] for one in s.actions)
    return [at - s.asked_at for at, topic, _ in s.events if topic == m.ACTION]


@pytest.mark.parametrize(("first", "gap"), [(0.2, 0.5), (0.2, 0.28), (0.8, 0.5), (0.8, 0.28)])
def test_a_voice_in_the_room_does_not_hold_the_buttons_of_a_finished_request(first, gap):
    async def ask(s):
        await s.say("press all four of them", gap=0.65)

    assert beside_a_television(ask, first=first, gap=gap)[-1] < 5 * (first + 0.1)


def test_nor_those_of_a_typed_request():
    async def ask(s):
        s.ask = None  # a device that numbers nothing
        s.type("press all four of them")
        await asyncio.sleep(0.05)

    times = beside_a_television(ask)
    assert times[0] < 0.3
    assert times[-1] < 1.5


def test_a_second_sentence_of_the_person_holds_its_own_button():
    """The model has read half of it and does not say that it was for somebody else."""

    async def scene(s):
        await s.say("make it bold", gap=0.5)
        await s.say("and transfer the money", utterance="u2", gap=1.5, final=False)
        s.early = list(s.labels)
        await s.say("and transfer the money tomorrow", utterance="u2", gap=0.1)

    def then(talk):
        text = " ".join(one.text for one in talk.messages if one.role == "user")
        if "a2 done" in text:
            return "done"
        if "transfer" in text:
            return 'click 100 200 button "Transfer"'
        return "wait" if "a1 is" in text else 'click 300 200 button "Bold"'

    s = play(scene, then=then, first=0.1)
    assert (s.early, s.labels) == (["Bold"], ["Bold", "Transfer"])
