# mypy: ignore-errors
"""Windows that change by themselves, in simulated time. The model is a made-up one that is always right."""

import pytest

from bench import reaction
from bench.reaction import SETTINGS, many, table
from bench.reaction_cases import CHANGING, EVERYDAY, SCENES


@pytest.mark.parametrize("scene", SCENES, ids=lambda s: s.name)
@pytest.mark.parametrize("name", ["own", "hosted"])
def test_every_scene_can_be_finished(scene, name):
    assert all(r.right for r in many([scene], 2, 0.6, SETTINGS[name]))


def test_a_hosted_model_reacts_about_as_soon_as_it_can_answer():
    """Until 26 December it took nine seconds, because it was asked every ten seconds only."""
    late = [r.reaction for r in many(CHANGING[:2], 6, 0.6, SETTINGS["hosted"])]
    assert max(late) < 2 * 600 + 500


def test_a_page_that_loads_for_long_is_seen_soon_after_it_is_there():
    """With looks at a fixed short distance they were used up after some seconds, and it took ten more."""
    slow = next(s for s in CHANGING if s.name == "a spinner for 20 s")
    for run in many([slow], 6, 0.6, SETTINGS["hosted"]):
        assert run.reaction < 1500
        assert run.questions <= 20


def test_steps_that_can_be_seen_together_come_in_one_answer():
    (form,) = many(EVERYDAY[:1], 1, 0.6, SETTINGS["hosted"])
    assert form.done == 7
    assert [b.place for b in form.beats] == [1, 2, 3, 4, 5, 6, 7]


def test_a_dialog_in_front_is_no_wrong_step():
    """What the model wanted to click is covered. That step does not run, and the next one is right."""
    for run in many([s for s in CHANGING if s.name == "a dialog covers it"], 6, 0.6, SETTINGS["hosted"]):
        assert run.right
        assert run.done <= 2


def test_the_table_and_the_command(capsys):
    assert reaction.main(["--first", "0.6", "--repeats", "1", "--settings", "hosted"]) == 0
    printed = capsys.readouterr().out
    assert "hosted, the model takes 600 ms" in printed
    assert "| a button comes late | 1 of 1 |" in printed
    assert table(many(EVERYDAY[:1], 1, 0.6, SETTINGS["own"])).splitlines()[-1].startswith("| all | 1 of 1 |")
