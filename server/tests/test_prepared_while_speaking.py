"""The first step goes out as soon as its part of the sentence is clear, and never against the finished one."""

import asyncio
from dataclasses import replace

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.controls import Control
from maximus_server.lines import parse_line
from maximus_server.prepared import Now, where_now

DARK = 'click 100 200 switch "Dark"'
LARGER = 'click 100 200 button "Larger"'
SETTINGS = 'click 100 200 row "Settings"'
SAVE = 'click 100 200 button "Save"'
SEND = 'click 100 200 button "Send"'


def once(line):
    """Writes the step until it was sent."""
    return lambda talk: "done" if "a1 is" in heard(talk) else line


def heard(talk):
    return " ".join(one.text for one in talk.messages if one.role == "user")


def growing(line, *said, gap=0.3, first=0.1, end=None, then=None):
    """The sentence grows, and ends with ``end``. ``s.early`` is what was out before that."""

    async def scene(s):
        await s.say(*said, gap=gap, final=False)
        s.early = list(s.labels)
        if end:
            await s.say(end, gap=0.1)

    return play(scene, then=then or once(line), first=first, seconds=8)


# ---- a sentence that grows -------------------------------------------------------------------------


@pytest.mark.parametrize("line", [DARK, LARGER])
def test_one_answer_is_enough_if_it_knew_that_the_part_was_over(line):
    word = "dark mode" if line == DARK else "larger"
    s = growing(line, f"make the text {word} then open", gap=0.5)
    assert len(s.early) == 1
    assert len(s.actions) == 1
    assert s.actions[0]["from_partial"] is True


def test_not_if_only_one_word_came_after_it():
    assert growing(DARK, "turn on dark mode", "turn on dark mode please", gap=0.5).early == []


@pytest.mark.parametrize(
    "line", [SAVE, SEND, 'click 100 200 link "Dark"', 'type field "Dark" "x"', "key enter"]
)
def test_what_is_not_undone_by_one_click_waits_for_the_end(line):
    s = growing(line, "save send dark then open", "save send dark then open the notes", gap=0.8,
                end="save send dark then open the notes")  # fmt: skip
    assert s.early == []
    assert len(s.actions) == 1
    assert s.actions[0]["from_partial"] is False


def test_words_that_only_add_break_no_answer_off():
    s = growing(
        DARK, "turn on dark mode then open", "turn on dark mode then open the settings", first=0.5, gap=0.4
    )
    assert len(s.early) == 1
    assert len(s.model.asked) == 1 or s.session.counters["overtaken"] == 0


def test_show_me_in_a_later_part_holds_nothing_up():
    s = growing(SETTINGS, "open the settings", "open the settings and show me", first=0.4)
    assert s.early == ["Settings"]


@pytest.mark.parametrize("end", ["beforehand", "a preview", "the difference"])
def test_but_a_switch_waits_for_it(end):
    """The person may want to see it first."""
    said = "turn on dark mode and show"
    s = growing(
        DARK, said, end=f"{said} me {end}", then=lambda talk: "wait" if "me " in heard(talk) else DARK
    )
    assert s.actions == []


@pytest.mark.parametrize("more", ["no wait", "but not now", "stop", "show me first", "unless it is late"])
def test_other_words_that_may_change_it_do(more):
    said = "turn on dark mode then open"

    def then(talk):
        return "wait" if more in heard(talk) else DARK

    assert growing(DARK, said, f"{said} {more}", first=0.4, gap=0.3, then=then).labels == []


# ---- a sentence that is corrected ------------------------------------------------------------------


def test_a_correction_wins_over_a_step_that_waits():
    """It was written, and waits for the end. Then it must be gone, and only the other one goes out."""
    first, second = 'click 100 200 button "Export"', 'click 100 400 button "Import"'

    async def scene(s):
        await s.say("press export", gap=0.8, final=False)
        s.waits = [one.target.label for one, _ in s.session._gate.queue]
        await s.say("press export no the other one", gap=0.8, final=False)
        s.still = [one.target.label for one, _ in s.session._gate.queue]
        await s.say("press export no the other one", gap=0.1)

    def then(talk):
        return "done" if "a1 is" in heard(talk) else second if "other" in heard(talk) else first

    s = play(scene, then=then, first=0.1, seconds=6)
    assert s.waits == ["Export"]
    assert "Export" not in s.still
    assert s.labels == ["Import"]


@pytest.mark.parametrize("said", ["make this a pie no a bar", "make this a pie and then no a bar"])
@pytest.mark.parametrize("first", [0.1, 0.4, 0.9])
@pytest.mark.parametrize("gap", [0.1, 0.28, 0.5])
def test_word_by_word_nothing_goes_out_after_the_no(said, first, gap):
    """Whatever the times are. A step may be out before the "no", but none for the old words after it."""
    words = said.split()

    async def scene(s):
        for count in range(1, len(words) + 1):
            await s.say(" ".join(words[:count]), gap=gap, final=False)
            if words[count - 1] == "no":
                s.at = asyncio.get_running_loop().time() - gap
        await s.say(said, gap=0.1)

    def then(talk):
        told = heard(talk)
        if " no" in told:
            return "done" if '"Bar"' in told else 'click 300 200 radio_button "Bar"'
        return 'click 400 200 radio_button "Pie"' if "pie" in told and '"Pie"' not in told else "wait"

    s = play(scene, then=then, first=first, seconds=10)
    late = [d for when, t, d in s.events if t == m.ACTION and when >= s.at and d["target"]["label"] == "Pie"]
    assert late == []
    assert s.labels[-1] == "Bar"


# ---- a stop while a step waits ---------------------------------------------------------------------


@pytest.mark.parametrize("line", [SAVE, DARK, 'type field "Name" "Ada"', "key enter"])
def test_a_stop_drops_a_step_that_waits(line):
    async def scene(s):
        await s.say("save dark name", gap=0.8, final=False)
        s.waits = len(s.session._gate.queue)
        await s.say("save dark name stop", gap=0.3, final=False)
        await s.say("save dark name stop", gap=0.1)

    def then(talk):
        return "wait" if "stop" in heard(talk) else line

    s = play(scene, then=then, first=0.1, seconds=8)
    assert s.waits == 1
    assert s.actions == []


@pytest.mark.parametrize("first", [0.1, 0.5, 1.0])
def test_a_stop_in_a_sentence_of_its_own(first):
    async def scene(s):
        await s.say("press save", gap=0.7, final=False)
        await s.say("stop", utterance="u2", gap=0.3)

    assert play(scene, then=lambda talk: "wait" if "stop" in heard(talk) else SAVE, first=first).actions == []


# ---- the end of a sentence -------------------------------------------------------------------------


def ends(line, asked, end, *, first=1.0, then=None):
    """The model is still busy with ``asked`` when the sentence ends."""

    async def scene(s):
        await s.say(asked, gap=0.7, final=False)
        s.ended = asyncio.get_running_loop().time()
        await s.say(end, gap=0.1)

    return play(scene, then=then or once(line), first=first, seconds=8)


def test_the_answer_about_a_whole_way_is_kept():
    s = ends(SETTINGS, "open the settings", "open the settings and turn on dark mode")
    assert s.session.counters["overtaken"] == 0
    assert s.labels == ["Settings"]
    sent = next(when for when, topic, _ in s.events if topic == m.ACTION)
    assert sent - s.ended < 0.5  # a new question would have taken a second
    assert s.actions[0]["from_partial"] is True  # the model does not know the end of it


@pytest.mark.parametrize("line", [SAVE, SEND, DARK, 'click 100 200 link "Settings"', "key enter"])
def test_but_nothing_that_changes_anything_goes_out_of_it(line):
    """Such a step comes only from the answer to the whole sentence."""
    s = ends(line, "open the settings", "open the settings and turn on dark mode")
    assert len(s.actions) == 1
    told = [talk for talk in s.model.asked if "dark mode" in heard(talk)]
    assert told
    sent = next(when for when, topic, _ in s.events if topic == m.ACTION)
    assert sent - s.ended >= 0.99


@pytest.mark.parametrize("more", ["no the notes", "but only the first page", "and don't open anything"])
def test_an_end_that_may_change_it_breaks_the_answer_off(more):
    whole = f"open the settings {more}"
    s = ends(
        SETTINGS, "open the settings", whole, then=lambda talk: "wait" if more in heard(talk) else SETTINGS
    )
    assert s.actions == []


def test_a_please_at_the_end_costs_no_question():
    """The step waited for the end, and nothing in the end can change it."""

    async def scene(s):
        await s.say("press save", gap=0.8, final=False)
        s.before = len(s.actions)
        await s.say("press save please", gap=0.05)
        s.after = len(s.actions)

    s = play(scene, then=once(SAVE), first=0.1, seconds=6)
    assert (s.before, s.after) == (0, 1)
    assert s.labels == ["Save"]


@pytest.mark.parametrize("more", ["as", "now not", "for later", "please not"])
def test_any_other_end_is_read_first(more):
    async def scene(s):
        await s.say("press save", gap=0.8, final=False)
        await s.say(f"press save {more}", gap=0.05)
        s.after = len(s.actions)

    s = play(scene, then=lambda talk: "wait" if more in heard(talk) else SAVE, first=0.1, seconds=6)
    assert s.after == 0
    assert s.actions == []


def streams(line, asked, *ends, utterance="u1"):
    """The answer about ``asked`` has begun when the sentence ends, so it is read to its end."""

    async def scene(s):
        await s.say(asked, gap=0.4, final=utterance != "u1")
        s.begun = len(s.actions)
        await s.say(*ends, utterance=utterance, gap=0.05)
        await asyncio.sleep(0.55)
        s.after = [one["target"]["label"] for one in s.actions]

    return play(scene, then=once(line), first=0.3, per_piece=0.06, seconds=8)


@pytest.mark.parametrize("line", [DARK, LARGER, SETTINGS])
def test_an_answer_that_has_begun_still_counts_after_the_end(line):
    word = {DARK: "turn on dark", LARGER: "make it larger", SETTINGS: "open the settings"}[line]
    s = streams(line, f"{word} then open", f"{word} then open the notes")
    assert s.begun == 0
    assert len(s.after) == 1
    assert s.actions[0]["from_partial"] is True


@pytest.mark.parametrize("line", [SAVE, SEND, 'click 100 200 link "Dark"'])
def test_but_not_for_a_step_that_one_click_does_not_undo(line):
    s = streams(line, "save send dark then open", "save send dark then open the notes")
    assert s.after == []
    assert len(s.actions) == 1


@pytest.mark.parametrize("end", ["turn on park then open the notes", "turn on dark then open it if you can"])
def test_nor_if_its_words_are_others_now_or_get_a_condition(end):
    assert streams(DARK, "turn on dark then open", end).after == []


def test_another_finished_sentence_is_always_read_first():
    """Its words may take anything back, in any language."""
    s = streams(DARK, "turn on dark then open the notes", "das andere bitte", utterance="u2")
    assert s.after == []


DOWNLOADS = 'click 100 200 row "Downloads"'


@pytest.mark.parametrize(
    "end",
    [
        "make that documents",
        "correction documents",
        "on second thoughts documents",
        "I said documents",
        "or better documents",
        "open documents correction pictures",
        "go to the folder in the list",
    ],
)
def test_words_that_are_no_plain_order_are_read_first(end):
    """Nobody can list all the ways to take something back. So what follows has to be an order itself."""
    whole = f"open downloads and {end}"
    s = ends(
        DOWNLOADS, "open downloads and", whole, then=lambda talk: "wait" if end in heard(talk) else DOWNLOADS
    )
    assert s.actions == []


def test_a_name_with_an_and_in_it_is_read_to_its_end():
    line, whole = 'click 100 200 row "Black"', "open the black and white folder"
    s = ends(line, "open the black", whole, then=lambda talk: "wait" if "folder" in heard(talk) else line)
    assert s.actions == []


@pytest.mark.parametrize("name", ["read and write", "point and click", "park and launch", "radio and press"])
@pytest.mark.parametrize("role", ["row", "switch"])
def test_nor_is_the_second_half_of_a_name_an_order(name, role):
    first = name.split()[0]
    line = f'click 100 200 {role} "{first.title()}"'
    then = lambda talk: "wait" if "folder" in heard(talk) else line  # noqa: E731
    assert ends(line, f"open the {first}", f"open the {name} folder", then=then).actions == []
    if role == "switch":
        assert growing(line, f"open the {name}", end=f"open the {name} folder", then=then).actions == []


def test_only_a_step_of_the_part_that_leads_somewhere_is_kept():
    """The model knew no more than "the notes" of the second part."""
    line, asked = 'click 100 200 row "Notes"', "open the settings and go to the notes"
    whole = f"{asked} archive"
    s = ends(line, asked, whole, then=lambda talk: "wait" if "archive" in heard(talk) else line)
    assert s.actions == []


@pytest.mark.parametrize(
    "end",
    [
        "provided it's night",
        "assuming it's night",
        "in case it's late",
        "in Slack",
        "disregard the switch",
        "strike the first bit",
        "that's wrong",
    ],
)
def test_a_switch_waits_too_if_the_end_may_narrow_it(end):
    s = streams(DARK, "turn on dark mode and open", f"turn on dark mode and open notes {end}")
    assert s.after == []


def test_two_things_for_one_verb_are_one_part():
    """Where they are to be turned off comes after both."""
    line, said = 'click 100 200 switch "Notifications"', "turn off the notifications and sounds for"
    assert growing(line, said, f"{said} Slack", gap=0.8).early == []


def test_what_one_sentence_says_proves_nothing_about_a_step_of_the_next():
    flip = 'click 100 400 switch "Dark"'

    async def scene(s):
        await s.say("make the dark text larger and open the notes", gap=0.6)
        await s.say("now flip the dark", utterance="u2", gap=1.0, final=False)
        s.early = list(s.labels)
        await s.say("now flip the dark switch in the preview", utterance="u2", gap=0.1)

    def then(talk):
        told = heard(talk)
        return (
            "wait" if "preview" in told else flip if "flip" in told else "wait" if "a1 is" in told else LARGER
        )

    s = play(scene, then=then, first=0.1, seconds=8)
    assert s.early == ["Larger"]


@pytest.mark.parametrize("line", ['fail "There are no settings."', 'ask "Which settings?"', "done"])
def test_what_else_a_kept_answer_says_does_not_end_the_request(line):
    """It is about a half of the sentence."""

    def then(talk):
        return once(DARK)(talk) if "dark" in heard(talk) else line

    s = ends(None, "open the settings", "open the settings and turn on dark mode", then=then)
    assert s.labels == ["Dark"]


# ---- when the model is asked -----------------------------------------------------------------------


def test_it_is_not_asked_about_a_this():
    s = growing(DARK, "make this", "make this a", "make this a bar chart", gap=0.2, then=lambda talk: "wait")
    assert "bar chart" in s.heard_by_model(0)


def test_but_after_a_pause_it_is():
    s = growing(DARK, "colour this", gap=1.0, then=lambda talk: "wait")
    assert "colour this" in s.heard_by_model(0)


def test_it_is_asked_about_a_whole_part_although_the_next_one_has_only_begun():
    s = growing(SETTINGS, "open the", "open the settings and", gap=0.3)
    assert s.early == ["Settings"]


# ---- the screen changes while a step waits -----------------------------------------------------------

THERE = (Control("Save", "button", 100, 200), Control("Name", "text field", 300, 300))


def at(line):
    return parse_line(line).action


@pytest.mark.parametrize(
    ("now", "found"),
    [
        (THERE, Now.SAME),
        ((Control("Save", "button", 100, 260), Control("Name", "text field", 300, 360)), Now.MOVED),
        ((Control("Banner", "label", 9, 9), *(replace(one, y=one.y + 60) for one in THERE)), Now.MOVED),
        ((Control("Save", "button", 100, 260), THERE[1]), Now.GONE),  # nothing else moved with it
        ((Control("Save", "button", 600, 700), Control("Other", "cell", 500, 500)), Now.GONE),
        ((Control("Save", "button", 100, 260),), Now.GONE),
        ((THERE[1],), Now.GONE),
        ((), Now.UNKNOWN),  # a list that failed says nothing
        (None, Now.UNKNOWN),
        ((*THERE, Control("Save", "button", 500, 500)), Now.SAME),  # it is still there
        ((Control("Save", "button", 1, 1), Control("Save", "button", 500, 500)), Now.GONE),
        ((Control("Save", "link", 100, 260), THERE[1]), Now.GONE),
    ],
)
def test_where_a_control_is_now(now, found):
    how, step = where_now(at(SAVE), THERE, now)
    assert how is found
    assert (step.x, step.y) == ((100, 260) if found is Now.MOVED else (100, 200))


@pytest.mark.parametrize("line", ["key enter", 'type field "Name" "Ada"', "scroll 500 500 0 100"])
def test_only_a_click_on_a_name_can_be_found_again(line):
    assert where_now(at(line), THERE, THERE)[0] is Now.UNKNOWN


def test_a_name_that_was_not_in_the_list_is_not_looked_for():
    assert where_now(at(SEND), THERE, THERE)[0] is Now.UNKNOWN


def names(frame, *controls):
    listed = [{"label": c.label, "role": c.role, "x": c.x, "y": c.y} for c in controls]
    return m.parse_names({"v": 1, "epoch": 1, "frame": frame, "controls": listed})


LARGE = (Control("Larger", "button", 100, 200), Control("Name", "text field", 300, 300))


def screen_changes(line, *then_there, there=THERE, first=0.1, end="press save"):
    """The step waits, the screen changes, and the person finishes the sentence."""

    async def scene(s):
        s.session.controls(names(1, *there))
        await s.say("press save", gap=0.8, final=False)
        s.before = len(s.model.asked)
        s.session.controls(names(2, *then_there))
        s.show(b"another", changed=(0, 0, 1000, 1000))
        await asyncio.sleep(0.6)
        s.between = len(s.model.asked)
        await s.say(end, gap=0.02)
        s.after = list(s.actions)

    return play(scene, then=once(line), first=first, seconds=6)


def test_a_step_whose_control_moved_is_ready_at_its_new_place():
    s = screen_changes(LARGER, *(replace(one, y=one.y + 60) for one in LARGE), there=LARGE)
    assert s.between == s.before  # nobody had to ask
    assert [(one["x"], one["y"], one["frame"]) for one in s.after] == [(100, 260, 2)]


@pytest.mark.parametrize("line", [SAVE, SEND, 'click 100 200 button "OK"'])
def test_a_step_that_nothing_undoes_never_goes_to_another_place_by_itself(line):
    """Another dialog may have a button of that name, too. So the model looks, while there is still time."""
    there = (replace(THERE[0], label=at(line).target.label), THERE[1])
    s = screen_changes(line, *(replace(one, y=one.y + 60) for one in there), there=there)
    assert s.between == s.before + 1


def test_nor_does_any_step_go_to_the_same_name_on_another_screen():
    other = (Control("Another", "cell", 500, 500), Control("Larger", "button", 600, 700))
    s = screen_changes(LARGER, *other, there=LARGE)
    assert s.between == s.before + 1
    assert all(one["x"] != 600 for one in s.after)


def test_a_step_whose_control_is_gone_is_asked_about_before_the_sentence_ends():
    s = screen_changes(SAVE, Control("Name", "text field", 300, 300))
    assert s.between == s.before + 1


def test_a_text_for_another_screen_is_looked_at_before_the_sentence_ends():
    """Text goes to whatever has the focus. The look takes no time if the person is still speaking."""
    s = screen_changes('type field "Name" "Ada"', *THERE)
    assert s.between == s.before + 1
    assert [one["frame"] for one in s.after] == [2]


def test_a_film_does_not_have_the_model_asked_again_and_again():
    async def scene(s):
        await s.say("write my name", gap=0.8, final=False)
        s.before = len(s.model.asked)
        for number in range(8):
            s.show(b"film%d" % number, changed=(0, 0, 1000, 1000))
            await asyncio.sleep(0.25)
        s.between = len(s.model.asked)
        await s.say("write my name", gap=0.1)

    s = play(scene, then=once('type field "Name" "Ada"'), first=0.1, seconds=6)
    assert s.between == s.before + 1
    assert len(s.actions) == 1


def test_a_text_is_not_typed_into_a_screen_that_the_model_never_saw():
    """The look while the person spoke does not count for what the screen shows when they end."""

    async def scene(s):
        await s.say("write my name", gap=0.8, final=False)
        for number in range(2):
            s.show(b"other%d" % number, changed=(0, 0, 1000, 1000))
            await asyncio.sleep(1.0)
        s.newest = s.shown
        await s.say("write my name", gap=0.05)

    s = play(scene, then=once('type field "Name" "Ada"'), first=0.1, seconds=6)
    assert [one["frame"] for one in s.actions] == [s.newest]


def test_a_control_that_comes_and_goes_does_not_have_the_model_asked_again_and_again():
    async def scene(s):
        s.session.controls(names(1, *THERE))
        await s.say("press save", gap=0.8, final=False)
        s.before = len(s.model.asked)
        for number in range(2, 10):
            s.session.controls(names(number, *(THERE if number % 2 else THERE[1:])))
            s.show(b"blink%d" % number, changed=(0, 0, 1000, 1000))
            await asyncio.sleep(0.3)
        s.between = len(s.model.asked)

    s = play(scene, then=once(SAVE), first=0.1, seconds=6)
    assert s.between == s.before + 1


@pytest.mark.parametrize("more", ["no wait", "stop", "but not", "if I say so", "and turn it off again"])
def test_a_model_that_overlooks_a_correction_does_not_start_early(more):
    """It has read these words and still writes the step. Then it waits until the sentence is over."""
    said = f"turn on dark mode and then {more}"
    s = growing(DARK, said, gap=0.5, then=lambda talk: DARK)
    assert s.labels == []
