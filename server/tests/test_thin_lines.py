"""The shapes in which real models write a line, and what is made of each."""

import pytest
from thin_stage import BODY, FIELD, SEARCH, play, typed

from maximus_server.controls import Control
from maximus_server.messages import Action, Target
from maximus_server.thin.reading import Focus, Unread, read

BODY_CLICK = Action("click", x=500, y=500, target=Target("Body", "field"))
CONTROLS = (FIELD, SEARCH, Control("Name", "field", 500, 300))


def steps(line, *, last=None, untargeted=False, controls=CONTROLS):
    focus = Focus()
    for action in last or ():
        focus = focus.after(action)
    return read(line, focus, controls, untargeted=untargeted).actions


@pytest.mark.parametrize(
    "line",
    [
        'type "hi"',
        'type 500 500 "hi"',
        'type field "Body" "hi"',
        'type 500 500 field "Body" "hi"',
        'type 500 500 text "Body" "hi"',
    ],
)
def test_a_text_after_the_click_on_its_field_is_only_typed(line):
    (action,) = steps(line, last=[BODY_CLICK])
    assert (action.kind, action.text, action.target.label) == ("type", "hi", "Body")


@pytest.mark.parametrize(
    "line", ['type 500 300 "hi"', 'type 500 300 field "Name" "hi"', 'type 500 300 "Name" "hi"']
)
def test_a_text_with_another_place_clicks_there_first(line):
    click, text = steps(line, last=[BODY_CLICK])
    assert (click.kind, click.x, click.y, click.target.label) == ("click", 500, 300, "Name")
    assert (text.kind, text.text, text.target.label) == ("type", "hi", "Name")


def test_what_is_selected_stays_selected():
    """A click after ``key cmd+a`` would put the text behind the old one."""
    select = Action("key", keys=("cmd", "a"))
    assert [a.kind for a in steps('type 500 500 field "Body" "hi"', last=[BODY_CLICK, select])] == ["type"]
    assert [a.kind for a in steps('type 500 500 field "Body" "hi"', last=[select])] == ["type"]


@pytest.mark.parametrize("keys", [("cmd", "t"), ("tab",), ("enter",)])
def test_after_some_keys_nobody_knows_the_field(keys):
    last = [BODY_CLICK, Action("key", keys=keys)]
    with pytest.raises(Unread, match="click the field first"):
        steps('type "hi"', last=last)
    (action,) = steps('type "hi"', last=last, untargeted=True)
    assert action == Action("type", text="hi")


def test_a_button_is_no_field_to_type_into():
    last = [Action("click", x=200, y=100, target=Target("Search", "button"))]
    assert steps('type "hi"', last=last, untargeted=True) == (Action("type", text="hi"),)
    with pytest.raises(Unread, match="click the field first"):
        steps('type "hi"', last=last)


@pytest.mark.parametrize("line", ["click 200 100", 'click 200 100 "Search"', "click 204 103"])
def test_a_click_without_a_role_or_name_takes_them_from_the_list(line):
    (action,) = steps(line)
    assert action.target == Target("Search", "button")


def test_a_name_is_never_made_up():
    with pytest.raises(Unread, match="ROLE"):
        steps("click 800 800")
    with pytest.raises(Unread, match="ROLE"):
        steps("click 200 100", controls=(SEARCH, Control("Go", "button", 206, 100)))


def test_a_name_that_only_the_model_saw_is_kept_as_it_wrote_it():
    (action,) = steps('click 800 800 "Next"')
    assert (action.x, action.y, action.target.label) == (800, 800, "Next")


@pytest.mark.parametrize(
    ("line", "keys"),
    [
        ("key Return", ("enter",)),
        ("key Command+S", ("cmd", "s")),
        ("key cmd+T", ("cmd", "t")),
        ('key "cmd+t"', ("cmd", "t")),
        ("key Escape", ("esc",)),
    ],
)
def test_keys_have_other_names_too(line, keys):
    assert steps(line)[0].keys == keys


def test_an_app_may_come_without_quotes():
    assert steps("open Google Chrome")[0].app == "Google Chrome"


@pytest.mark.parametrize(
    "line", ['type ""', "click", "key cmd+", "tap 1 2", 'click 1200 3 button "X"', "open"]
)
def test_the_rest_goes_back_with_a_reason(line):
    with pytest.raises(Unread) as found:
        steps(line)
    assert str(found.value)


def test_in_a_request_the_place_of_a_text_is_clicked():
    s = play(typed("write hi"), ['type 500 500 field "Body" "hi"', "done"])
    assert s.did == ["Body", "type hi"]


def test_in_a_request_the_field_of_the_answer_before_counts():
    s = play(typed("write hi"), [BODY, 'type "hi"', "done"])
    assert s.did == ["Body", "type hi"]
    assert s.actions[1]["target"]["label"] == "Body"


def test_after_a_new_tab_the_text_goes_out_without_a_field_if_the_device_takes_that():
    s = play(
        typed("new tab and go to x.com"), ['key cmd+t\ntype "x.com"\nkey enter', "done"], untargeted=True
    )
    assert s.did == ["cmd+t", "type x.com", "enter"]
    assert "target" not in s.actions[1]


def test_an_older_device_is_never_sent_a_text_without_a_field():
    s = play(typed("new tab and go to x.com"), ['key cmd+t\ntype "x.com"\nkey enter', "done"])
    assert s.did == ["cmd+t"]
    assert "click the field first" in s.question(1)
