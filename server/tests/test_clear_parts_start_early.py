"""A step starts before the sentence is over if its part is over and one more click takes it back."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.clear import MORE_WORDS, has_gone_on
from maximus_server.controls import Control
from maximus_server.harmless import is_taken_back_at_once
from maximus_server.holding import Holder
from maximus_server.joining import Part
from maximus_server.lines import parse_line

TAKEN_BACK = [
    'click 100 200 checkbox "Milk"',
    'click 100 200 check_box "Milch"',
    'click 100 200 radio_button "Bar"',
    'click 100 200 radio "棒"',
    'click 100 200 switch "Dark"',
    'click 100 200 toggle "Wi-Fi"',
]
NOT_AT_ONCE = [
    'click 100 200 button "Transfer"',
    'click 100 200 button "Bar"',
    'click 100 200 button "Kaldır"',
    'click 100 200 button "送信"',
    'click 100 200 link "Abmelden"',
    'click 100 200 menu_item "Move to Bin"',
    'click 100 200 text "Buy now"',
    'click 100 200 thing "Whatever"',
    'click 100 200 row "Downloads"',  # it starts early anyway, and nothing has to be taken back
    'double 100 200 checkbox "Milk"',
    'right 100 200 switch "Dark"',
    'drag 100 200 300 400 switch "Dark"',
    'type field "Name" "Ada"',
    "key enter",
    "key space",
    "key delete",
    "scroll 500 500 0 -300",
]


def action(line):
    found = parse_line(line).action
    assert found is not None, line
    return found


@pytest.mark.parametrize("line", TAKEN_BACK)
def test_one_more_click_takes_a_switch_back(line):
    assert is_taken_back_at_once(action(line))


@pytest.mark.parametrize("line", NOT_AT_ONCE)
def test_nothing_else_counts_as_taken_back_at_once(line):
    assert not is_taken_back_at_once(action(line))


@pytest.mark.parametrize("x", [100, 300])
def test_a_button_is_none_although_the_model_calls_it_a_switch(x):
    """The list of the picture knows better. The one of that name counts, and the one at that place."""
    controls = (Control("Senden", "button", 100, 200), Control("Dark", "link", 300, 200))
    assert not is_taken_back_at_once(action(f'click {x} 200 switch "Senden"'), controls)
    real = (Control("Dark", "check box", 100, 200),)
    assert is_taken_back_at_once(action('click 100 200 switch "Dark"'), real)


# ---- when a part of a sentence is over -------------------------------------------------------------


def test_the_words_have_gone_on_after_two_more():
    assert MORE_WORDS == 2
    then = {"u1": "turn on dark mode"}
    assert not has_gone_on(then, then)
    assert not has_gone_on(then, {"u1": "turn on dark mode please"})
    assert has_gone_on(then, {"u1": "Turn on dark mode, and then"})
    assert has_gone_on(then, {"u1": "turn on dark mode", "u2": "open the notes"})


def test_they_have_not_if_the_words_from_before_are_others_now():
    then = {"u1": "turn on dark mode"}
    assert not has_gone_on(then, {"u1": "turn on park mode and then"})
    assert not has_gone_on(then, {"u1": "turn on dark"})
    assert not has_gone_on(then, {"u2": "open the notes"})


@pytest.mark.parametrize("more", ["and do not", "but don't um", "and never"])
def test_they_have_not_while_a_no_is_open(more):
    """What the person does not want was not said yet. It may be this."""
    assert not has_gone_on({"u1": "turn on dark mode"}, {"u1": f"turn on dark mode {more}"})


# ---- in a session ----------------------------------------------------------------------------------

SAID = ("turn on dark mode", "turn on dark mode and then", "turn on dark mode and then open the notes")


def sentence(line, *said, controls=(), names_it_again=True, first=0.1):
    """The person says more and more of a sentence. Returns how many steps were out after each part."""
    said = said or SAID

    async def scene(s):
        if controls:
            s.session.controls(m.parse_names({"v": 1, "epoch": 1, "frame": 1, "controls": list(controls)}))
        s.out_after = []
        for part in said[:-1]:
            await s.say(part, gap=1, final=False)
            s.out_after.append(len(s.actions))
        await s.say(said[-1], gap=0.1)

    def then(talk):
        asked = [one.text for one in talk.messages if one.role == "user"]
        if any("a1 is" in text for text in asked):
            return "done"
        return line if names_it_again or len(asked) == 1 else "wait"

    return play(scene, then=then, first=first, seconds=6)


@pytest.mark.parametrize("line", TAKEN_BACK[2:5])
def test_a_switch_starts_once_the_sentence_has_gone_on(line):
    s = sentence(line)
    assert s.out_after == [0, 1]
    assert len(s.actions) == 1
    assert (s.actions[0]["from_partial"], s.actions[0]["clause_clear"]) == (True, True)


def test_it_waits_for_the_second_word_after_its_part():
    s = sentence(TAKEN_BACK[4], SAID[0], SAID[0] + " please", SAID[0] + " please and", SAID[2])
    assert s.out_after == [0, 0, 1]


def test_it_waits_if_the_model_does_not_name_it_again():
    """Then nobody has said that it still holds after the newer words."""
    s = sentence(TAKEN_BACK[4], names_it_again=False)
    assert s.out_after == [0, 0]


@pytest.mark.parametrize("line", [*NOT_AT_ONCE[:6], *NOT_AT_ONCE[12:16]])
def test_everything_else_waits_for_the_end_however_long_the_sentence_is(line):
    s = sentence(line, *SAID[:2], SAID[1] + " open", SAID[1] + " open the", SAID[2] + " for me")
    assert s.out_after == [0, 0, 0, 0]
    assert [one["from_partial"] for one in s.actions] == [False]


def test_a_button_waits_although_the_model_calls_it_a_switch():
    there = {"label": "Senden", "role": "button", "x": 100, "y": 200}
    s = sentence('click 100 200 switch "Senden"', controls=(there,))
    assert s.out_after == [0, 0]
    assert len(s.actions) == 1


def test_it_waits_while_a_no_is_open():
    said = (SAID[0], SAID[0] + " and do not", SAID[0] + " and do not touch the rest")
    assert sentence(TAKEN_BACK[4], *said).out_after == [0, 0]


def test_it_waits_if_the_words_before_it_were_heard_as_others():
    said = (SAID[0], "turn on park mode and then", "turn on park mode and then stop")
    assert sentence(TAKEN_BACK[4], *said).out_after == [0, 0]


def test_what_is_taken_back_in_the_same_sentence_never_starts():
    """The model reads "no" before two more words are known, and does not name the step again."""

    async def scene(s):
        await s.say("make this a pie", gap=1, final=False)
        await s.say("make this a pie chart no", gap=1, final=False)
        s.early = list(s.labels)
        await s.say("make this a pie chart no a bar", gap=0.1)

    def then(talk):
        asked = " ".join(one.text for one in talk.messages if one.role == "user")
        if "a1 is" in asked:
            return "done"
        return 'click 300 200 radio_button "Bar"' if " no" in asked else 'click 400 200 radio_button "Pie"'

    s = play(scene, then=then, first=0.1, seconds=6)
    assert (s.early, s.labels) == ([], ["Bar"])


def test_the_second_of_two_starts_early_too():
    """Each one is counted from the words that the model knew when it wrote it."""

    async def scene(s):
        s.out_after = []
        said = "tick milk and bread and then go on"
        for part in (said[:9], said[:19], said[:28], said):
            await s.say(part, gap=1, final=False)
            s.out_after.append(list(s.labels))
        await s.say("tick milk and bread and then go on please", gap=0.1)

    def then(talk):
        asked = " ".join(one.text for one in talk.messages if one.role == "user")
        steps = ['click 100 200 checkbox "Milk"'] if "a1 is" not in asked else []
        if "bread" in asked and "a2 is" not in asked:
            steps.append('click 100 300 checkbox "Bread"')
        return "\n".join(steps) or "done"

    s = play(scene, then=then, first=0.1, seconds=6)
    assert s.out_after == [[], ["Milk"], ["Milk", "Bread"], ["Milk", "Bread"]]
    assert [one["from_partial"] for one in s.actions] == [True, True]


@pytest.mark.parametrize(("state", "early"), [("live", 1), ("gap", 0)])
def test_a_sentence_that_was_cut_off_holds_it(state, early):
    """Nobody knows what was said in between."""

    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, SAID[0], "live"))
        await asyncio.sleep(1)
        s.session.spoken(Part("mic", 1, SAID[0], state))
        await asyncio.sleep(0.2)
        s.session.spoken(Part("mic", 2 if state == "gap" else 1, SAID[1], "live"))
        await asyncio.sleep(1)
        s.early = len(s.actions)

    def then(talk):
        return "wait" if any("a1 is" in one.text for one in talk.messages) else TAKEN_BACK[4]

    assert play(scene, then=then, first=0.1, seconds=1).early == early


# ---- words that the model has not read yet ---------------------------------------------------------


def slow_model(*later):
    """Its answers take a second, and the person says something new every half second."""

    async def scene(s):
        await s.say(SAID[0], SAID[1], gap=0.5, final=False)
        for part in later:
            await s.say(part, gap=0.5, final=False)
        await asyncio.sleep(1)
        s.early = len(s.actions)
        await s.say(later[-1] + " please", gap=0.1)

    def then(talk):
        return "done" if any("a1 is" in one.text for one in talk.messages) else TAKEN_BACK[4]

    return play(scene, then=then, first=1.0, seconds=8).early


def test_it_goes_ahead_of_newer_words_that_the_model_has_not_read():
    """A model that is slower than the person never has read all of them."""
    assert slow_model(SAID[1] + " open", SAID[1] + " open the", SAID[2]) == 1


@pytest.mark.parametrize("more", ["no wait", "but not", "stop"])
def test_unless_those_may_change_it(more):
    said = f"{SAID[1]} {more}"
    assert slow_model(said, said, said) == 0


@pytest.mark.parametrize("from_half", [True, False])
def test_a_row_behind_it_waits_until_the_model_has_read_them(from_half):
    """Only the part that is over goes ahead. What was not held for the sentence is as careful as before."""

    class Session:
        _from_half = from_half
        frames = type("Frames", (), {"names": staticmethod(lambda number: None)})()

        def _must_hear_all(self, action, frame):
            return False

        def _all_but_thanks(self, action):
            return False

    frame = type("Frame", (), {"number": 1})()
    row = action('click 100 200 row "Downloads"')
    assert Holder._stays(Session(), row, frame, True)
    assert not Holder._stays(Session(), row, frame, False)
    assert Holder._stays(Session(), action(TAKEN_BACK[4]), frame, True) is not from_half
