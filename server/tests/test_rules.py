import pytest

from maximus_server.messages import Action, Target
from maximus_server.refusals import forbidden, negated_verbs
from maximus_server.rules import needs_finished_speech


def click(label):
    return Action("click", x=1, y=1, target=Target(label, "button"))


@pytest.mark.parametrize(
    ("text", "verbs"),
    [
        ("don't close that", {"close"}),
        ("Do not send it yet", {"send"}),
        ("save it without closing the window", {"close"}),
        ("never delete anything", {"delete"}),
        ("please don’t ever quit Mail", {"quit"}),
        ("close that", set()),
        ("don't worry, close that", {"worry"}),
    ],
)
def test_what_the_person_said_not_to_do(text, verbs):
    assert negated_verbs(text) == verbs


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("don't close that", click("Close")),
        ("don't close that", click("Close window")),
        ("make it blue but don't close it", Action("key", keys=("cmd", "w"))),
        ("write the reply but don't send it", click("Send")),
        ("write the reply but don't send it", Action("key", keys=("cmd", "enter"))),
        ("tidy up without deleting anything", click("Move to Trash")),
        ("close that. no don't close it", click("Close")),
    ],
)
def test_the_forbidden_thing_is_blocked(text, action):
    assert forbidden(action, text)


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("close that", click("Close")),
        ("don't close that one, close the other one", click("Close")),
        ("don't close that", click("Blue")),
        ("close the left one but don't close the right one", click("Close")),
        ("don't close that", Action("point", x=1, y=1, text="Close")),
        ("don't send it", Action("scroll", x=1, y=1, dx=0, dy=5)),
    ],
)
def test_other_things_are_not_blocked(text, action):
    assert not forbidden(action, text)


@pytest.mark.parametrize("label", ["Send", "Delete", "Buy now", "Close", "Share…", "Empty Trash"])
def test_consequential_controls_wait_for_the_end_of_the_sentence(label):
    assert needs_finished_speech(click(label))


def test_harmless_steps_do_not_wait():
    assert not needs_finished_speech(click("Bar"))
    assert not needs_finished_speech(Action("open_app", app="Send"))
    assert not needs_finished_speech(Action("highlight", x=1, y=1, text="Send"))
    assert needs_finished_speech(Action("key", keys=("cmd", "q")))
    assert not needs_finished_speech(Action("key", keys=("cmd", "b")))
