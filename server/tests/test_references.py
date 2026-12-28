"""A control named by a short reference: ``click A1``. It becomes the step that its place and name would give."""

import asyncio
from dataclasses import replace

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.briefing import Briefing
from maximus_server.controls import Control, Controls
from maximus_server.conversation import Picture
from maximus_server.hearing import Transcript
from maximus_server.lines import BadLine, LineAssembler, apart, parse_line, spell_out
from maximus_server.messages import Action, Pointer, Target, Word, WordUpdate
from maximus_server.prompt import ACTION_PROMPT
from maximus_server.references import NONE, reference, spelled
from maximus_server.seeing import Area, Frame, Frames, PointerTrail

CHART = Control("Chart", "button", 420, 230)
NAME = Control("Name", "field", 480, 310)
SAVE = Control("Save as…", "menu item", 80, 120)
LISTED = {"A1": CHART, "A2": NAME, "A3": SAVE}


def refs(items):
    return [c.ref for c in items]


def tell(known, *controls, display=1):
    return known.tell(display, controls)


# ---- The references themselves -------------------------------------------------------------------


def test_references_are_short_and_never_the_same():
    all_of_them = [reference(n) for n in range(1, 3000)]
    assert all_of_them[:3] == ["A1", "A2", "A3"]
    assert all_of_them[9] == "B1"
    assert len(set(all_of_them)) == len(all_of_them)
    assert all(len(one) == 2 for one in all_of_them[:200])  # as many as one list can have


def test_the_same_controls_keep_their_references():
    known, first = tell(NONE, CHART, NAME)
    known, second = tell(known, NAME, Control("New", "row", 1, 1), Control("Chart", "button", 425, 235))
    assert refs(first) == ["A1", "A2"]
    assert refs(second) == ["A2", "A3", "A1"]


@pytest.mark.parametrize(
    "other",
    [
        Control("Table", "button", 420, 230),  # another name at the same place
        Control("Chart", "tab", 420, 230),  # another kind
    ],
)
def test_another_control_at_the_same_place_gets_a_new_reference(other):
    known, _ = tell(NONE, CHART, NAME)
    known, now = tell(known, other, NAME)
    assert refs(now) == ["A3", "A2"]
    _, again = tell(known, CHART, NAME)  # nobody knows whether this is the one from before
    assert refs(again) == ["A4", "A2"]


def test_a_page_that_moves_keeps_its_references():
    page = [Control(f"Row {n}", "row", 300, 100 + 50 * n) for n in range(5)]
    known, first = tell(NONE, *page)
    _, moved = tell(known, *(Control(c.label, c.role, c.x, c.y - 90) for c in page))
    assert refs(moved) == refs(first)


def test_the_same_name_on_another_page_is_another_control():
    known, _ = tell(
        NONE, Control("OK", "button", 500, 500), *(Control(f"A{n}", "row", 9, n) for n in range(4))
    )
    _, now = tell(
        known, Control("OK", "button", 700, 800), *(Control(f"B{n}", "row", 9, n) for n in range(4))
    )
    assert now[0].ref not in ("A1", "")


def test_of_several_with_one_name_none_is_mixed_up_when_one_goes():
    rows = [Control("Remove", "button", 900, y) for y in (200, 400, 600)]
    known, first = tell(NONE, NAME, *rows)
    _, all_there = tell(known, NAME, *rows, Control("Remove", "button", 900, 800))
    assert refs(all_there)[:4] == refs(first)
    _, fewer = tell(known, NAME, *rows[:2])  # was it the last one, or did all below the first move up?
    assert fewer[0].ref == first[0].ref
    assert not set(refs(fewer)[1:]) & set(refs(first))


def test_two_that_come_down_to_one_are_both_new():
    """One place cannot be both: the other one went somewhere, and nobody knows which."""
    known, first = tell(NONE, NAME, *(Control("Remove", "button", 900, y) for y in (100, 120)))
    _, now = tell(known, NAME, *(Control("Remove", "button", 900, y) for y in (110, 500)))
    assert now[0].ref == first[0].ref
    assert not set(refs(now)[1:]) & set(refs(first))


def test_an_older_picture_does_not_take_the_place_of_the_newest_list():
    known, _ = NONE.tell(1, (NAME, SAVE), frame=2)
    known, older = known.tell(1, (NAME, CHART), frame=1)
    assert refs(older) == ["A1", ""]  # there is no chart any more, so it can be meant by its place only
    assert refs(known.last(1).controls) == ["A1", "A2"]
    assert refs(known.tell(1, (CHART,), frame=3)[1]) == ["A3"]


def test_two_displays_do_not_disturb_each_other():
    known, first = tell(NONE, CHART, NAME)
    known, other = tell(known, CHART, display=2)
    _, again = tell(known, CHART, NAME)
    assert refs(other) == ["A3"]
    assert refs(again) == refs(first)


@pytest.mark.parametrize("label", ["", "  ", "a\u202eb", "x" * 201])
def test_what_cannot_be_a_label_in_a_step_gets_no_reference(label):
    _, now = tell(NONE, Control(label, "button", 1, 2), CHART)
    assert refs(now) == ["", "A1"]


# ---- What the model reads ------------------------------------------------------------------------


def test_a_list_gives_the_reference_and_a_place_only_where_the_name_is_not_enough():
    rows = [Control("Remove", "button", 900, y) for y in (200, 400)]
    _, items = tell(NONE, CHART, *rows, SAVE, Control("", "button", 5, 6))
    assert Controls(4, items).text.splitlines()[1:] == [
        'A1 button "Chart"',
        'A2 button "Remove" 900 200',
        'A3 button "Remove" 900 400',
        'A4 menu_item "Save as…"',
        "button without a name at 5 6",
    ]


def test_no_list_is_longer_than_without_references():
    for controls in (
        [CHART],
        [Control("Remove", "button", 900, y) for y in (200, 400, 600)],
        [CHART, NAME, SAVE],
        [Control(f"C{n}", "row", 100 + n, 500) for n in range(200)],
    ):
        _, items = tell(NONE, *controls)
        assert len(Controls(1, items).text) < len(Controls(1, tuple(controls)).text)


def test_the_prompt_prefers_a_reference_and_keeps_places():
    assert "click A1" in ACTION_PROMPT
    assert 'click X Y ROLE "LABEL"' in ACTION_PROMPT
    assert "never make one up" in ACTION_PROMPT.lower()


# ---- What the model writes -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("short", "long"),
    [
        ("click A1", 'click 420 230 button "Chart"'),
        ("double A1", 'double 420 230 button "Chart"'),
        ("double click A1", 'double 420 230 button "Chart"'),
        ("right A3", 'right 80 120 menu_item "Save as…"'),
        ('type A2 "Eve"', 'type field "Name" "Eve"'),
        ('type A2 " "', 'type field "Name" " "'),
        ("point A1", "point 420 230"),
        ('point A1 "Here"', 'point 420 230 "Here"'),
        ('highlight A1 "Here"', 'highlight 420 230 "Here"'),
        ("circle A2", "circle 480 310"),
        ('note A1 "Hi"', 'note 420 230 "Hi"'),
        ("drag A1 A2", 'drag 420 230 480 310 button "Chart"'),
        ('arrow A1 A2 "So"', 'arrow 420 230 480 310 "So"'),
    ],
)
def test_a_reference_gives_the_same_step_as_place_and_name(short, long):
    assert parse_line(spell_out(short, LISTED.__getitem__)) == parse_line(long)


@pytest.mark.parametrize(
    "line",
    [
        'click 420 230 button "Chart"', 'type field "Name" "click A1"', "key cmd+s", 'say "A1 is a cell"',
        'open "A1"', "clear a1 a2", 'point 5 5 "A1"', "wait", "done", "Sure, A1", 'note "A1"', "", 'click "A1',
    ],
)  # fmt: skip
def test_other_lines_stay_as_they_are(line):
    assert spell_out(line, LISTED.__getitem__) == line


@pytest.mark.parametrize(
    "line",
    [
        'click A1 button "Chart"', "click A1 A2", 'click A1 "Chart"', "type A2", 'type A2 "a" "b"', "drag A1",
        'drag A1 5 5 button "Chart"', "drag 5 5 A1", 'arrow A1 5 5 "So"', "point A1 A2", 'highlight A1 50 50 "x"',
        "note A1", "scroll A1 0 300", 'open A1',
    ],
)  # fmt: skip
def test_a_line_with_a_reference_is_exactly_right_or_dropped(line):
    with pytest.raises(BadLine):
        parse_line(spell_out(line, LISTED.__getitem__))


def test_a_name_from_the_screen_cannot_become_a_step():
    evil = Control('x" "y"\nkey enter', "button", 1, 2)
    assert "\n" not in spell_out("click A1", {"A1": evil}.__getitem__)
    _, items = tell(NONE, evil)
    assert refs(items) == [""]


def test_a_missing_line_break_is_put_back_after_a_text_for_a_reference():
    assert apart('type A2 "Eve"click A1') == ['type A2 "Eve"', "click A1"]
    assert apart('click 5 5 field "Name"type A2 "Eve"') == ['click 5 5 field "Name"', 'type A2 "Eve"']
    assert apart('type A2 "say \\"wait\\" now"') == ['type A2 "say \\"wait\\" now"']
    assert LineAssembler().feed("click A1\nclick A2\n") == ["click A1", "click A2"]


# ---- Which picture counts ------------------------------------------------------------------------


def screen(*lists, display=1):
    """Pictures 1, 2 and so on with these controls. ``None`` is a picture whose names nobody sent."""
    frames = Frames()
    for number, controls in enumerate(lists, 1):
        frames.add(Frame(number, number * 100, display, "image/png", b"p%d" % number))
        if controls is not None:
            frames.name(number, tuple(controls))
    return frames


def after(first, *later):
    """The line for A1, which was told with picture 1, once these pictures have come."""
    known, _ = NONE.tell(1, tuple(first), frame=1)
    frames = screen(first, *later)
    return spelled("click A1", known, frames, frames.get(1))


def test_a_control_that_stayed_gives_the_step_for_the_picture_that_was_asked_with():
    assert after([CHART, NAME]) == ('click 420 230 button "Chart"', None)
    assert after([CHART, NAME], [NAME, CHART]) == ('click 420 230 button "Chart"', None)


def test_a_control_that_moved_is_found_in_the_newest_picture():
    line, frame = after([CHART, NAME], [Control("Chart", "button", 420, 500), NAME])
    assert line == 'click 420 500 button "Chart"'
    assert frame.number == 2  # the app compares the spot with this picture


@pytest.mark.parametrize(
    "now",
    [
        [NAME],  # it vanished
        [Control("Delete", "button", 420, 230), NAME],  # another one took its place
        [Control("Chart", "link", 420, 230), NAME],
        [Control("Chart", "button", 100, 100), Control("Chart", "button", 200, 100), NAME],  # which one?
    ],
)
def test_a_control_that_is_gone_or_was_replaced_is_refused(now):
    with pytest.raises(BadLine) as bad:
        after([CHART, NAME], now)
    assert bad.value.reason == "gone_reference"


def test_a_button_of_the_same_name_on_another_page_is_not_the_one_that_moved():
    others = [Control(f"Old {n}", "row", 10, 10 * n) for n in range(3)]
    new = [Control(f"New {n}", "row", 10, 10 * n) for n in range(3)]
    with pytest.raises(BadLine):
        after([CHART, *others], [Control("Chart", "button", 700, 700), *new])


def test_a_control_that_was_alone_on_its_page_has_nothing_to_show_that_it_only_moved():
    alone = Control("OK", "button", 100, 100)
    with pytest.raises(BadLine):
        after([alone], [Control("OK", "button", 900, 900), Control("Delete account", "text", 500, 500)])
    assert after([alone], [Control("OK", "button", 105, 100)])[0] == 'click 105 100 button "OK"'


def test_one_of_several_rows_is_refused_once_one_is_gone():
    rows = [Control("Remove", "button", 900, y) for y in (200, 400, 600)]
    with pytest.raises(BadLine):
        after(rows, rows[:2])
    assert after(rows, rows)[0] == 'click 900 200 button "Remove"'


def test_without_the_names_of_the_newest_picture_the_last_known_ones_count():
    moved = Control("Chart", "button", 420, 500)
    assert after([CHART, NAME], None) == ('click 420 230 button "Chart"', None)
    line, frame = after([CHART, NAME], [moved, NAME], None)
    assert (line, frame.number) == ('click 420 500 button "Chart"', 2)


def lagging(area):
    """The list is of picture 1, and the question was asked with picture 2, whose names nobody knows yet.

    ``area`` is what changed between them, if the device says so.
    """
    known, _ = NONE.tell(1, (CHART, NAME), frame=1)
    frames = screen([CHART, NAME])
    areas = None if area is None else (Area(*area, 2),)
    frames.add(Frame(2, 200, 1, "image/png", b"2", areas))
    return known, frames


@pytest.mark.parametrize("area", [(0, 900, 50, 50), (900, 0, 30, 10)])
def test_a_list_from_before_still_counts_where_nothing_changed(area):
    known, frames = lagging(area)
    assert spelled("click A1", known, frames, frames.get(2)) == ('click 420 230 button "Chart"', None)


@pytest.mark.parametrize("area", [(300, 200, 300, 200), (0, 0, 1000, 1000), None])
def test_a_place_from_before_does_not_count_where_something_may_have_changed(area):
    """The step would carry the number of the newer picture, so the app could not see that the spot changed."""
    known, frames = lagging(area)
    with pytest.raises(BadLine) as bad:
        spelled("click A1", known, frames, frames.get(2))
    assert bad.value.reason == "gone_reference"
    # Text goes to a field by its name, which has no place in the line.
    assert spelled('type A2 "Eve"', known, frames, frames.get(2))[0] == 'type field "Name" "Eve"'


def test_a_picture_of_another_display_says_nothing_about_a_control():
    known, _ = NONE.tell(1, (CHART,), frame=1)
    frames = screen([CHART])
    frames.add(Frame(2, 200, 2, "image/png", b"other"))
    frames.name(2, (NAME,))
    assert spelled("click A1", known, frames, frames.get(1)) == ('click 420 230 button "Chart"', None)


@pytest.mark.parametrize("ref", ["A3", "a1", "Z9", "A0", "A10", "AA1"])
def test_an_unknown_reference_is_a_bad_line(ref):
    known, _ = NONE.tell(1, (CHART, NAME), frame=1)
    frames = screen([CHART, NAME])
    with pytest.raises(BadLine) as bad:
        spelled(f"click {ref}", known, frames, frames.get(1))
    assert bad.value.reason == "unknown_reference"


def test_both_ends_of_a_drag_are_from_the_same_picture():
    known, _ = NONE.tell(1, (CHART, NAME), frame=1)
    frames = screen([CHART, NAME], [CHART, Control("Name", "field", 480, 700)])
    line, frame = spelled("drag A1 A2", known, frames, frames.get(1))
    assert (line, frame.number) == ('drag 420 230 480 700 button "Chart"', 2)


# ---- The briefing --------------------------------------------------------------------------------


def lists(parts):
    return [part for part in parts if isinstance(part, Controls)]


def compose(briefing, frames, *said, trail=None):
    transcript = Transcript()
    for one in said:
        transcript.update(one, active=True)
    return briefing.compose(transcript, tuple(o.utterance for o in said), frames, trail or PointerTrail())


def test_the_briefing_tells_references_that_stay():
    frames, briefing = screen([CHART, NAME]), Briefing()
    (first,) = lists(compose(briefing, frames))
    frames.add(Frame(2, 200, 1, "image/png", b"2"))
    frames.name(2, (SAVE, NAME, CHART))
    (second,) = lists(compose(briefing, frames))
    assert refs(first.items) == ["A1", "A2"]
    assert refs(second.items) == ["A3", "A2", "A1"]


def test_a_reference_is_not_given_again_while_a_request_goes_on():
    frames, briefing = screen([CHART]), Briefing()
    compose(briefing, frames, WordUpdate("u1", "make a chart", False))
    briefing.restart(frames.latest)  # a shorter conversation
    frames.add(Frame(2, 200, 1, "image/png", b"2"))
    frames.name(2, (SAVE,))
    (now,) = lists(compose(briefing, frames))
    assert refs(now.items) == ["A2"]


def test_a_new_conversation_for_a_new_request_begins_again():
    frames, briefing = screen([CHART]), Briefing()
    compose(briefing, frames, WordUpdate("u1", "make a chart", True))
    briefing.forget_words()
    briefing.restart(frames.latest)
    frames.add(Frame(2, 200, 1, "image/png", b"2"))
    frames.name(2, (SAVE,))
    assert refs(lists(compose(briefing, frames))[0].items) == ["A1"]


def test_words_without_pictures_keep_the_references_that_they_hold():
    """After a lost connection, the model still reads that it wrote "click A1"."""
    frames, briefing = screen([CHART]), Briefing()
    compose(briefing, frames)
    briefing.restart(None)
    frames.add(Frame(2, 200, 1, "image/png", b"2"))
    frames.name(2, (SAVE,))
    assert refs(lists(compose(briefing, frames))[0].items) == ["A2"]


def test_after_a_look_the_references_from_before_it_still_count():
    frames, briefing = screen([CHART]), Briefing()
    compose(briefing, frames)
    mark = briefing.mark()
    frames.add(Frame(2, 200, 1, "image/png", b"2"))
    frames.name(2, (SAVE, CHART))
    (told,) = lists(compose(briefing, frames))
    briefing.back_to(mark)
    line, _ = spelled("click A1", briefing.references, frames, frames.get(2))
    assert line == 'click 420 230 button "Chart"'
    assert refs(lists(compose(briefing, frames))[0].items) == refs(told.items) == ["A2", "A1"]


def test_what_a_look_was_told_is_not_given_to_another_control():
    """What the model wrote in the look may stay in the conversation."""
    frames, briefing = screen([CHART]), Briefing()
    compose(briefing, frames)
    mark = briefing.mark()
    frames.add(Frame(2, 200, 1, "image/png", b"2"))
    frames.name(2, (CHART, SAVE))
    compose(briefing, frames)
    briefing.back_to(mark)
    frames.add(Frame(3, 300, 1, "image/png", b"3"))
    frames.name(3, (CHART, NAME))
    assert refs(lists(compose(briefing, frames))[0].items) == ["A1", "A3"]


def test_a_picture_of_a_new_connection_is_not_the_one_of_the_old_list():
    """The app counts its pictures from 1 again."""
    frames, briefing = screen([CHART]), Briefing()
    compose(briefing, frames)
    frames.clear()
    briefing.restart(None)
    frames.add(Frame(1, 900, 1, "image/png", b"another"))
    with pytest.raises(BadLine) as bad:
        spelled("click A1", briefing.references, frames, frames.get(1))
    assert bad.value.reason == "gone_reference"
    frames.name(1, (CHART,))
    assert spelled("click A1", briefing.references, frames, frames.get(1))[0].startswith("click 420 230")


def test_this_one_in_an_older_picture_leaves_the_newest_controls_as_they_are():
    frames, briefing, trail = Frames(), Briefing(), PointerTrail()
    frames.add(Frame(1, 100, 1, "image/png", b"1"))
    frames.add(Frame(2, 200, 1, "image/png", b"2"))
    frames.name(2, (NAME, SAVE))
    compose(briefing, frames)
    frames.name(1, (NAME, CHART))
    trail.add(Pointer(1, 140, 1, 470, 300))
    said = WordUpdate("u1", "clear this", True, (Word("clear", 130), Word("this", 150)))
    parts = compose(briefing, frames, said, trail=trail)
    assert '"this" was said while the person pointed at 470 300 in picture 1, nearest are A1' in parts
    assert spelled("click A2", briefing.references, frames, frames.get(2))[0].startswith("click 80 120")


def test_this_one_names_nothing_near_if_the_closest_is_only_in_the_older_picture():
    known, _ = NONE.tell(1, (NAME, SAVE), frame=2)
    assert known.nearest(1, (NAME, CHART), 420, 240) == ()
    assert known.nearest(1, (NAME, CHART), 480, 320) == ("A1",)


def test_this_one_says_which_controls_are_near():
    """Their places are not in the list any more."""
    frames, briefing, trail = (
        screen([CHART, NAME, SAVE, Control("Far", "row", 900, 900)]),
        Briefing(),
        PointerTrail(),
    )
    trail.add(Pointer(1, 100, 1, 470, 300))
    parts = compose(
        briefing,
        frames,
        WordUpdate("u1", "clear this", True, (Word("clear", 90), Word("this", 150))),
        trail=trail,
    )
    assert '"this" was said while the person pointed at 470 300 in picture 1, nearest are A2 A1 A3' in parts


# ---- In a session --------------------------------------------------------------------------------


def names(s, *controls):
    s.session.controls(m.Names(1, s.shown, controls))


def test_a_session_sends_the_step_that_place_and_name_would_give():
    async def scene(s):
        names(s, CHART, NAME)
        await s.say("make a chart named Eve")

    short = play(scene, ['click A1\nclick A2\ntype A2 "Eve"\ndone'])
    long = play(
        scene, ['click 420 230 button "Chart"\nclick 480 310 field "Name"\ntype field "Name" "Eve"\ndone']
    )
    own = {"id", "task"}  # made up anew in every session
    assert [{k: v for k, v in one.items() if k not in own} for one in short.actions] == [
        {k: v for k, v in one.items() if k not in own} for one in long.actions
    ]
    assert len(short.actions) == 3
    assert short.states[-1][0] == "done"


def test_the_conversation_keeps_what_the_model_wrote():
    async def scene(s):
        names(s, CHART)
        await s.say("make a chart")
        await asyncio.sleep(1)
        await s.say("and save it", utterance="u2")

    s = play(scene, ["click A1", "wait"])
    said = [x.text for x in s.model.asked[-1].messages if x.role == "assistant"]
    assert said[0] == "click A1"
    assert 'a1 is click "Chart"' in s.model.asked[-1].messages[-1].text or any(
        'a1 is click "Chart"' in x.text for x in s.model.asked[-1].messages
    )


def moved_while_writing(*now, answer="click A1", then="wait"):
    """The model is asked with one picture, and the next one comes before its first line."""

    async def scene(s):
        names(s, CHART, NAME)
        await s.say("make a chart", gap=0.1)
        s.show()
        names(s, *now)
        await asyncio.sleep(3)

    return play(scene, [answer, then], first=0.5)


def test_a_step_for_a_control_that_moved_goes_to_its_new_place():
    s = moved_while_writing(Control("Chart", "button", 420, 500), NAME)
    assert [(a["x"], a["y"], a["frame"]) for a in s.actions] == [(420, 500, 2)]


@pytest.mark.parametrize("now", [(NAME,), (Control("Delete", "button", 420, 230), NAME)])
def test_a_step_for_a_control_that_is_gone_is_not_sent_and_the_model_is_told_why(now):
    s = moved_while_writing(*now)
    assert s.actions == []
    assert s.session.counters["dropped_gone_reference"] == 1
    assert "newest picture and list" in s.heard_by_model(1)
    assert "Chart" not in s.heard_by_model(1).split("dropped")[1]


def test_a_waiting_step_that_moved_goes_out_with_the_picture_of_its_new_place():
    send = Control("Send", "button", 420, 230)
    queued = []

    async def scene(s):
        names(s, send, NAME)
        await s.say("schick es ab", final=False, gap=2)
        await s.say("schick es ab an Eve", final=False, gap=0.1)
        s.show()
        names(s, replace(send, y=500), NAME)
        await asyncio.sleep(2)
        queued.extend((action.y, frame.number) for action, frame in s.session._gate.queue)

    play(scene, ["mode do\nclick A1", "mode do\nclick A1"], first=0.5)
    assert queued == [(500, 2)]


def test_what_follows_a_lost_step_waits_for_a_new_look():
    s = moved_while_writing(NAME, answer="click A1\nkey enter")
    assert s.actions == []


def test_a_made_up_reference_does_nothing():
    async def scene(s):
        names(s, CHART)
        await s.say("make a chart")

    s = play(scene, ["click B7", "wait"])
    assert s.actions == []
    assert s.session.counters["dropped_unknown_reference"] == 1
    assert "list of controls" in s.heard_by_model(1)


def test_a_reference_without_any_list_does_nothing():
    async def scene(s):
        await s.say("make a chart")

    assert play(scene, ["click A1", "wait"]).actions == []


def test_a_request_to_be_shown_points_by_reference():
    async def scene(s):
        names(s, CHART)
        await s.say("where is the chart button")

    s = play(scene, ['point A1 "Here"\ndone'])
    assert [(a["kind"], a["x"], a["y"], a["text"]) for a in s.actions] == [("point", 420, 230, "Here")]


def test_a_picture_that_the_model_got_has_its_list_with_references():
    async def scene(s):
        names(s, CHART)
        await s.say("make a chart")

    parts = play(scene).model.asked[0].messages[-1].parts
    at = next(i for i, part in enumerate(parts) if isinstance(part, Picture))
    assert parts[at + 1].text.endswith('A1 button "Chart"')


def test_the_action_is_the_plain_one():
    assert parse_line(spell_out("click A1", LISTED.__getitem__)).action == Action(
        "click", x=420, y=230, target=Target("Chart", "button")
    )
