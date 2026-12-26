"""What the model writes down from a screen: a line of its own, and not the end of its work."""

import pytest
from stage import play

from maximus_server.runtime import Options
from maximus_server.shorten import KEEP_ENTRIES, KEEP_NOTES, shorter
from maximus_server.tasks import TaskLog

NOTE = 'remember "the lamp costs 48.35"\n'
OPTIONS = Options()


def click(n):
    return f'click {n} {n} button "B{n}"\n'


async def order(s):
    await s.say("put the price of the lamp into the form")


def test_the_person_sees_nothing_of_it():
    s = play(order, [NOTE + click(1) + "done"])
    assert "48.35" not in repr(s.events)
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("before", [0, 1])
def test_after_a_note_alone_the_model_is_asked_at_once(before):
    """The real model wrote it as an answer of its own in most cases, and nobody may wait for that."""
    s = play(order, [*map(click, range(before)), NOTE, click(9) + "done"])
    assert s.labels[-1] == "B9"
    assert s.states[-1][0] == "done"
    asked = s.model.at
    assert asked[before + 1] - asked[before] < 0.3
    assert "do not wait" not in s.heard_by_model(before + 1)


def test_notes_between_steps_do_not_use_up_the_patience_with_the_model():
    answers = [a for n in range(1, 7) for a in (f'remember "value {n}"\n', click(n))]
    s = play(order, [*answers, "done"], seconds=30)
    assert len(s.actions) == 6
    assert s.states[-1][0] == "done"


def test_a_model_that_only_writes_notes_is_stopped():
    """The person is asked once how to begin."""
    s = play(order, [], then=NOTE, seconds=60)
    assert s.states[-1][0] == "asking"
    assert len(s.model.asked) <= OPTIONS.max_model_errors + 1


def test_there_is_an_end_to_old_notes():
    log = TaskLog()
    for n in range(KEEP_NOTES + 5):
        log.add("remembered", "t1", 1, text=f"note {n} " + "x" * 999)
    for n in range(KEEP_ENTRIES):
        log.add("step", "t1", 1, step=f"a{n}", what="click")
    said = shorter(log, "", None).messages[1].text
    assert "note 4 " not in said
    assert "note 5 " in said
    assert "x" * 301 not in said
