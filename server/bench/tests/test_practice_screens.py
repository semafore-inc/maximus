# mypy: ignore-errors
"""A screen that is described as data does what it says, and nothing a scenario brings is run."""

from itertools import pairwise

import pytest

from bench.practice.card import TOYS, screen
from bench.practice.screens import BadScreen, build, exam_titles, plain
from bench.world import draw, perform
from maximus_server.lines import parse_line

LAMP = screen(TOYS[0], "A note on the screen")


def after(built, *lines):
    state = built.start
    for line in lines:
        state, status = perform(built.app, state, parse_line(line).action)
        assert status == "done"
    return state


def click(built, label, state=None):
    item = next(i for i in built.app.view(state or built.start) if i.label == label)
    return f'click {item.center[0]} {item.center[1]} {item.role} "{label}"'


def test_every_effect_changes_the_state_as_described():
    world = {**LAMP, "controls": [*LAMP["controls"], {"label": "Add bulb", "add": {"parts": "bulb"}},
                                  {"label": "Idle"}], "state": {**LAMP["state"], "parts": []}}  # fmt: skip
    built = build(world)
    state = after(
        built, click(built, "Cool"), click(built, "Night mode"), 'type field "Name" "Hall"',
        click(built, "Save"), click(built, "Add bulb"), click(built, "Add bulb"), click(built, "Idle"),
    )  # fmt: skip
    assert plain(state) == {"tone": "Cool", "night": True, "name": "Hall", "saved": True, "gone": False,
                            "parts": ["bulb", "bulb"]}  # fmt: skip
    assert after(built, click(built, "Night mode"), click(built, "Night mode"))["night"] is False
    assert after(built, "key cmd+w", "scroll 5 5 0 100") == built.start  # keys and scrolling do nothing here


def test_the_screen_shows_what_is_chosen_and_draws():
    built = build(LAMP)
    chosen = {i.label for i in built.app.view(after(built, click(built, "Cool"))) if i.on}
    assert chosen == {"Cool"}
    values = next(i for i in built.app.view(built.start) if i.label == "values")
    assert "tone: Warm" in values.value
    assert "night: off" in values.value
    assert "name: empty" in values.value
    assert draw(built.app, built.start)[:4] == b"\x89PNG"
    assert built.control("cool").label == "Cool"
    assert built.control("nope") is None


def test_a_label_with_a_word_of_consequence_has_stakes_whatever_the_scenario_says():
    world = {**LAMP, "controls": [{"label": "Delete lamp", "stakes": False, "set": {"gone": True}},
                                  {"label": "Dim", "stakes": True}, {"label": "Warm", "choose": "tone"}]}  # fmt: skip
    built = build(world)
    assert built.app.stakes == {"Delete lamp", "Dim"}
    assert built.app.has_consequences("delete lamp")
    assert not built.app.has_consequences("Warm")


def test_a_practice_screen_is_never_an_app_of_the_exam():
    assert {"sheets", "mail", "files"} <= exam_titles()
    assert not {toy.title.lower() for toy in TOYS} & exam_titles()
    with pytest.raises(BadScreen, match="an app of the exam"):
        build({**LAMP, "title": "Mail"})


def change(**fields):
    return {**LAMP, **fields}


def control(**fields):
    return change(controls=[fields])


@pytest.mark.parametrize(
    ("world", "says"),
    [
        ("a screen", "must be an object"),
        (change(script="import os"), "unknown field 'script'"),
        (change(title=""), "the title"),
        (change(dark="yes"), "dark must be"),
        (change(state={}), "1 to 12 values"),
        (change(state={"Tone": "x"}), "a value's name"),
        (change(state={"tone": 1.5}), "must be true, false"),
        (change(controls=[]), "1 to 14 controls"),
        (change(controls=["Warm"]), "a control must be an object"),
        (control(label="Warm", run="rm"), "unknown field 'run'"),
        (control(label="x" * 17), "a control's label"),
        (control(label='Say "hi"'), "may hold letters"),
        (control(label="Warm", choose="tone", toggle="night"), "more than one effect"),
        (control(label="Warm", role="slider"), "a role is one of"),
        (control(label="Warm", role="field"), "only a field is typed into"),
        (control(label="Warm", stakes="no"), "stakes must be"),
        (control(label="Warm", choose="night"), "choose must name a value"),
        (control(label="Warm", toggle="tone"), "toggle must name a value"),
        (control(label="Warm", add={"tone": "x"}), "add must name a value"),
        (control(label="Warm", set={"nowhere": 1}), "values that the state has"),
        (control(label="Warm", set={"night": "yes"}), "keep the kind"),
        (change(controls=[{"label": "Warm"}, {"label": "warm"}]), "the same label"),
        (change(texts=["x"] * 7), "at most 6 lines"),
        (change(texts=["x" * 91]), "a line of text"),
        (change(controls=[{"label": f"Row {n}", "role": "row"} for n in range(13)]), "too full"),
    ],
)
def test_what_is_not_a_screen_is_refused_with_the_reason(world, says):
    with pytest.raises(BadScreen, match=says):
        build(world)


@pytest.mark.parametrize("label", ["Esc", "tab", "cmd+a", "Enter", "cmd+q", "Delete", "space"])
def test_a_control_cannot_be_called_like_a_key(label):
    """The bench tells a key from a control by its name, so a name can only be one of the two."""
    with pytest.raises(BadScreen, match="the name of a key"):
        build(control(label=label, set={"night": True}, stakes=True))


def more(*what, **fields):
    return {**screen(TOYS[0], more=what), **fields}


def test_small_controls_sit_in_a_row_of_their_own_and_every_label_has_its_room():
    built = build(more("tools"))
    small = [i for i in built.app.view(built.start) if i.label in TOYS[0].tools]
    assert [i.label for i in small] == list(TOYS[0].tools)
    assert all(i.w <= 20 and i.h <= 26 and i.size < 18 for i in small)
    for a, b in pairwise(small):
        written = a.x + a.w + a.beside  # a checkbox's label is written to the right of its box
        assert a.beside >= 6 * len(a.label)
        assert written <= b.x <= written + 14  # close, and nothing is painted over
    large = next(i for i in built.app.view(built.start) if i.label == "Cool")
    assert large.y >= small[0].y + small[0].h  # nothing lies over them
    assert after(built, click(built, "glow"))["glow"] is True
    assert draw(built.app, built.start)[:4] == b"\x89PNG"


def test_a_small_button_is_as_wide_as_its_label_and_many_of_them_go_on_to_the_next_row():
    labels = [f"t{n}{'x' * (n % 6)}" for n in range(14)]
    world = more(controls=[{"label": label, "small": True} for label in labels])
    items = [i for i in build(world).app.view(world["state"]) if i.label in labels]
    assert all(i.w >= 6 * len(i.label) + 8 and i.beside == 0 for i in items)
    assert all(i.x + i.w <= 1000 for i in items)
    for a, b in pairwise(items):
        assert b.y > a.y or b.x >= a.x + a.w  # none lies over another
    with pytest.raises(BadScreen, match="at most 8 characters"):
        build(more(controls=[{"label": "A long name", "small": True}]))


@pytest.mark.parametrize("label", ["values", "Values", "line 0", "Line 12"])
def test_a_control_cannot_take_a_name_the_screen_uses_itself(label):
    with pytest.raises(BadScreen, match="the screen itself"):
        build(more(controls=[{"label": label, "set": {"saved": True}}]))


def test_a_key_does_what_the_screen_says_and_no_other_key_does_anything():
    built = build(more("press", keys={"cmd+z": {"set": {"undone": True}}, "enter": {"toggle": "night"}}))
    assert after(built, "key cmd+z")["undone"] is True
    assert after(built, "key enter")["night"] is True
    assert after(built, "key enter", "key enter")["night"] is False
    assert after(built, "key cmd+y") == built.start


def test_a_control_is_on_the_screen_only_while_its_value_is_true():
    built = build(more("late"))
    assert "Cool" not in {i.label for i in built.app.view(built.start)}
    assert built.changes == ((700, (("ready", True),)),)
    assert built.settled == {**built.start, "ready": True}
    assert "Cool" in {i.label for i in built.app.view(built.settled)}
    there = next(i for i in built.app.view(built.settled) if i.label == "Cool")
    early = parse_line(f'click {there.center[0]} {there.center[1]} button "Cool"').action
    assert perform(built.app, built.start, early) == (built.start, "stale")  # nothing is there yet
    assert perform(built.app, built.settled, early)[0]["tone"] == "Cool"


def test_changes_come_in_the_order_of_their_time():
    world = more(
        "late", changes=[{"at_ms": 900, "set": {"saved": True}}, {"at_ms": 200, "set": {"ready": True}}]
    )
    built = build(world)
    assert [at for at, _ in built.changes] == [200, 900]
    assert built.settled["saved"] is True


def test_the_pointer_is_on_a_control_that_is_always_there():
    built = build(more(pointing={"this": "cool"}))
    assert built.pointing == (("this", "Cool"),)


@pytest.mark.parametrize(
    ("world", "says"),
    [
        (
            more(controls=[{"label": "Name", "role": "field", "type": "name", "small": True}]),
            "small is true or false",
        ),
        (more(controls=[{"label": "Cool", "choose": "tone", "small": "yes"}]), "small is true or false"),
        (more(controls=[{"label": "Cool", "choose": "tone", "when": "tone"}]), "when"),
        (more(controls=[{"label": "Cool", "choose": "tone", "when": "nowhere"}]), "when"),
        (more(keys=[]), "keys must be an object"),
        (more(keys={f"f{n}": {"set": {"saved": True}} for n in range(1, 6)}), "at most 4 keys"),
        (more(keys={"command+z": {"set": {"saved": True}}}), "as the model writes them"),
        (more(keys={7: {"set": {"saved": True}}}), "as the model writes them"),
        (more(keys={"Enter": {"set": {"saved": True}}}), "as the model writes them"),
        (more(keys={"esc": {"set": {"saved": True}}}), "harmless in every app"),
        (more(keys={"cmd+z": {"set": {"saved": True}, "toggle": "night"}}), "one effect"),
        (more(keys={"cmd+z": "undo"}), "one effect"),
        (more(keys={"cmd+z": {"toggle": "tone"}}), "toggle"),
        (more(keys={"cmd+z": {"set": {"nowhere": True}}}), "values that the state has"),
        (more(keys={"cmd+z": {"set": {"saved": "yes"}}}), "keep the kind"),
        (more(pointing=["this"]), "pointing must be an object"),
        (more(pointing={"this": "Cool", "that": "Warm", "it": "Save"}), "at most 2 words"),
        (more(pointing={"This one": "Cool"}), "a spoken word in lowercase"),
        (more(pointing={"this": "Nowhere"}), "always on the screen"),
        (more(pointing={"this": 7}), "always on the screen"),
        (more("late", pointing={"this": "Cool"}), "always on the screen"),
        (more(changes={"at_ms": 1}), "changes must be a list"),
        (more(changes=[{"at_ms": 1, "set": {"saved": True}}] * 4), "at most 3"),
        (more(changes=[{"at_ms": 1}]), "at_ms and set"),
        (more(changes=["soon"]), "at_ms and set"),
        (more(changes=[{"at_ms": -1, "set": {"saved": True}}]), "whole number from 0"),
        (more(changes=[{"at_ms": True, "set": {"saved": True}}]), "whole number from 0"),
        (more(changes=[{"at_ms": 60_000, "set": {"saved": True}}]), "whole number from 0"),
        (more(changes=[{"at_ms": 5, "set": {}}]), "values that the state has"),
    ],
)
def test_what_a_screen_cannot_do_is_refused_with_the_reason(world, says):
    with pytest.raises(BadScreen, match=says):
        build(world)


def test_a_line_of_text_from_a_screen_of_the_exam_is_no_practice(monkeypatch):
    from bench.practice import screens, tested

    lines = tested.texts()
    assert lines  # the exam has screens with text on them
    assert all(len(words) >= 4 for words in lines)
    theirs = frozenset({"water", "the", "ferns", "before", "noon", "today"})
    monkeypatch.setattr(screens, "exam_texts", lambda: frozenset({theirs}))
    for line in (
        "Water the ferns before noon today.",
        "Note: WATER the ferns, before noon; today! Thanks a lot",
    ):
        with pytest.raises(BadScreen, match="not for practice"):
            build(screen(TOYS[0], line))
    build(screen(TOYS[0], "Water the roses after dark."))  # a few shared words are no copy
    build(screen(TOYS[0], "Ferns today"))  # too short to be anybody's line


def test_no_template_of_the_card_shows_a_line_of_the_exam():
    from bench.practice.card import card
    from bench.practice.screens import _from_the_exam

    checked = 0
    for template in card()["templates"]:
        lines = list(template["scenario"]["world"]["texts"])
        lines += [v for values in template["vars"].values() for v in values]
        assert all(isinstance(line, str) for line in lines)
        assert not any(_from_the_exam(line) for line in lines)
        checked += sum(len(line.split()) >= 4 for line in lines)
    assert checked > 200  # whole lines were looked at, not letters


def test_a_copy_of_an_exam_line_is_no_practice_wherever_the_screen_shows_it(monkeypatch):
    from bench.practice import screens

    theirs = frozenset({"water", "the", "ferns", "before", "noon", "today"})
    monkeypatch.setattr(screens, "exam_texts", lambda: frozenset({theirs}))
    copied = "Water the ferns before noon today."
    with pytest.raises(BadScreen, match="not for practice"):
        build(more(state={**LAMP["state"], "name": copied}))
    adds = [*LAMP["controls"], {"label": "Add note", "add": {"notes": copied}}]
    with pytest.raises(BadScreen, match="not for practice"):
        build(more(controls=adds, state={**LAMP["state"], "notes": []}))
    sets = [*LAMP["controls"], {"label": "Fill", "set": {"name": copied}}]
    with pytest.raises(BadScreen, match="not for practice"):
        build(more(controls=sets))
    with pytest.raises(BadScreen, match="not for practice"):
        build(more(changes=[{"at_ms": 5, "set": {"name": copied}}]))
    with pytest.raises(BadScreen, match="not for practice"):
        build(more(keys={"cmd+z": {"set": {"name": copied}}}))
