# mypy: ignore-errors
"""A screen that is described as data does what it says, and nothing a scenario brings is run."""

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
