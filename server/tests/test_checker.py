import asyncio
import logging
import re

import pytest

from maximus_server.checker import KEEP_CHARS, Checker, Verdict, pattern_for
from maximus_server.models import End, ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.seeing import Frame
from maximus_server.testing.virtual import run_virtual

BEFORE = Frame(1, 0, 1, "image/png", b"before")
AFTER = Frame(2, 9, 1, "image/png", b"after")
STEPS = {"a1": 'click "Bar"', "a2": "scroll"}
YES, UNSURE = Verdict("yes"), Verdict("unsure")


def check(*answers, before=BEFORE, after=AFTER, steps=STEPS, goal="move it", misread=None):
    model = ScriptedModel(list(answers), then="")
    got = run_virtual(Checker(model, on_misread=misread).check(before, after, steps, goal))
    return got, model


def test_verdicts():
    got, model = check('yes a1\nno a2 "It did not move"\nunsure goal')
    assert got == {"a1": YES, "a2": Verdict("no", "It did not move"), "goal": UNSURE}
    assert len(model.asked) == 1
    asked = model.asked[0].messages[-1]
    assert [p.number for p in asked.parts if not isinstance(p, str)] == [1, 2]


def test_the_question_shows_the_labels_apart_and_ends_with_the_lines_to_fill_in():
    _, model = check("yes a1\nyes a2\nyes goal")
    asked = model.asked[0].messages[-1].text
    assert '[a1] click "Bar"\n[a2] scroll\n[goal] the whole request is finished: "move it"' in asked
    assert asked.endswith("write nothing else:\n___ a1\n___ a2\n___ goal")


#: What Qwen4-35B-A3B and Holo-3.1-4B wrote on a GPU, letter by letter, and the steps they were asked about.
RAW = [
    ("yes the whole request is finished: \"make this a bar chart please\"", {}),
    ('yes click "Send"', {"a1": 'click "Send"'}),
    ('yes Blue\nno Right "It is still on the left"', {"a1": 'click "Blue"', "a2": 'click "Right"'}),
    ("\n".join(["yes thewholequestisr"] * 30), {}),
]  # fmt: skip


@pytest.mark.parametrize(("raw", "steps"), RAW)
def test_an_answer_without_a_label_is_asked_for_once_more_and_then_unsure(raw, steps):
    kept = []
    got, model = check(raw, raw, steps=steps, goal="make this a bar chart please", misread=kept.append)
    assert set(got.values()) == {UNSURE}
    assert len(model.asked) == 2
    assert kept == [raw, raw]


@pytest.mark.parametrize(("raw", "steps"), [case for case in RAW if "\nno " not in case[0]])
def test_the_second_answer_counts(raw, steps):
    labels = [*steps, "goal"]
    got, model = check(raw, "\n".join(f"yes {label}" for label in labels), steps=steps)
    assert set(got.values()) == {YES}
    *_, said, again = model.asked[1].messages
    assert (said.role, said.text) == ("assistant", raw[:KEEP_CHARS])
    assert again.text.endswith("\n".join(f"___ {label}" for label in labels))


def test_only_what_is_missing_is_asked_for_again():
    """This model left out ``goal``, also when it was held to a form."""
    got, model = check("yes a1", "no goal", steps={"a1": 'click "Bar"'})
    assert got == {"a1": YES, "goal": Verdict("no")}
    assert model.asked[1].messages[-1].text.endswith("write nothing else:\n___ goal")


def test_a_second_answer_cannot_change_the_first():
    got, _ = check("no a1\nyes a2", "yes a1\nyes goal")
    assert got["a1"].answer == "no"


def test_two_steps_with_the_same_text_are_never_mixed_up():
    got, _ = check('yes click "Bar"', steps={"a1": 'click "Bar"', "a2": 'click "Bar"'}, goal=None)
    assert set(got.values()) == {UNSURE}


@pytest.mark.parametrize(
    "said",
    ["Yes, a1 worked!", "yes a9", "probably a2", "yes [goal]", "yes goal.", "yes goal, almost", "Yes goal", "goal yes",
     "- yes goal", "yes  goal", "yes goal is reached", "yes goalpost", "___ goal"],
)  # fmt: skip
def test_nothing_loose_counts(said):
    got, _ = check(said)
    assert set(got.values()) == {UNSURE}
    assert set(got) == {"a1", "a2", "goal"}


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("no goal the basket is still empty", "the basket is still empty"),  # Qwen4, word for word
        ('no goal the "Bar" button is not selected', 'the "Bar" button is not selected'),
        ('no goal "the "Bar" button is not selected"', 'the "Bar" button is not selected'),
        (r'no goal "the \"Bar\" button is not selected"', 'the "Bar" button is not selected'),
        ("no goal: nothing changed", "nothing changed"),
        ("no goal.", None),
        ('No goal "x"', "x"),
        ('no [goal] "x"', "x"),
        ("- no goal", None),
        (f'no goal "{"x" * 400}"', "x" * 300),
    ],
)
def test_a_no_counts_in_any_form_and_nobody_is_asked_until_it_is_a_yes(line, reason):
    got, model = check(line, "yes goal", steps={})
    assert got["goal"].answer == "no"
    assert (got["goal"].reason or "").strip('"') == (reason or "")
    assert len(model.asked) == 1
    assert check(f"yes goal\n{line}", steps={})[0]["goal"].answer == "no"


@pytest.mark.parametrize("tail", ['no goal "the chart is sti', "no goal", "unsure goal", "yes goal"])
def test_an_answer_that_was_cut_off_is_never_a_yes(tail):
    model = Holds((tail, False), "yes goal")
    got = run_virtual(Checker(model).check(BEFORE, AFTER, {}, "move it"))
    assert got["goal"].answer == {"n": "no", "u": "unsure", "y": "yes"}[tail[0]]
    assert len(model.patterns) == (2 if tail == "yes goal" else 1)


def test_a_no_about_nobody_knows_what_cannot_become_a_yes():
    raw = 'yes Blue\nno Right "It is still on the left"'
    steps = {"a1": 'click "Blue"', "a2": 'click "Right"'}
    got, _ = check(raw, "yes a1\nyes a2", steps=steps, goal=None)
    assert got == {"a1": YES, "a2": UNSURE}  # a line for each, so the second one was about a2
    got, _ = check(raw, "yes a1\nyes a2\nyes goal", steps=steps)
    assert set(got.values()) == {UNSURE}
    got, _ = check(raw, "yes a1\nno a2\nno goal", steps=steps)
    assert [v.answer for v in got.values()] == ["unsure", "no", "no"]


def test_a_no_without_a_label_weakens_a_yes_in_the_same_answer():
    assert check("yes goal\nno the chart is still a table", steps={})[0]["goal"] == UNSURE
    got, _ = check("yes a1\nno the chart is still a table", "yes goal", steps={"a1": "scroll"})
    assert got == {"a1": YES, "goal": UNSURE}


def test_the_first_answer_counts_but_a_yes_can_be_taken_back():
    assert check("no goal\nyes goal")[0]["goal"].answer == "no"
    assert check("yes goal\nno goal")[0]["goal"].answer == "no"
    assert check("yes goal\nunsure goal")[0]["goal"].answer == "unsure"


def test_two_equal_pictures_confirm_nothing_and_ask_nobody():
    got, model = check("yes a1", after=Frame(2, 9, 1, "image/png", b"before"))
    assert got["a1"].answer == "unsure"
    assert model.asked == []


def test_looking_without_a_step_uses_the_same_form():
    raw = 'yes the whole request is finished: "what is it?"'
    model = ScriptedModel([raw, "yes goal"])
    got = run_virtual(Checker(model).look(BEFORE, BEFORE, "what is it?", ("A chart",)))
    assert got == {"goal": YES}
    asked = model.asked[0].messages[-1].text
    assert "No step was carried out on the computer." in asked
    assert 'The person was shown: "A chart"' in asked
    assert asked.endswith("___ goal")


def test_what_was_not_understood_is_kept_out_of_the_log(caplog):
    with caplog.at_level(logging.DEBUG):
        check('yes the whole request is finished: "secret plan"', goal="secret plan")
    assert "lacks 3 of 3 items" in caplog.text
    assert "secret" not in caplog.text


class Holds:
    """A model that takes a pattern."""

    name = "holds"

    def __init__(self, *answers):
        self.answers, self.patterns = list(answers), []

    async def stream(self, conversation, *, max_tokens):
        raise AssertionError("asked without a pattern")
        yield

    async def stream_matching(self, conversation, *, max_tokens, pattern):
        self.patterns.append(pattern)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text, complete, *slow = answer if isinstance(answer, tuple) else (answer, True)
        await asyncio.sleep(slow[0] if slow else 0)
        yield text
        yield End(complete)

    async def warm(self, conversation):
        pass


def test_a_model_that_takes_a_pattern_gets_one_for_the_labels_that_are_asked():
    model = Holds("yes a1", "yes goal")
    got = run_virtual(Checker(model).check(BEFORE, AFTER, {"a1": "scroll"}, "move it"))
    assert got == {"a1": YES, "goal": YES}
    assert model.patterns == [pattern_for(["a1", "goal"]), pattern_for(["goal"])]


def test_what_was_understood_counts_even_if_the_model_fails_then():
    model = Holds("yes a1", ModelError("gone"))
    got = run_virtual(Checker(model).check(BEFORE, AFTER, {"a1": "scroll"}, "move it"))
    assert got == {"a1": YES, "goal": UNSURE}


def test_a_second_answer_that_comes_too_late_does_not_cost_the_first():
    async def main():
        model = Holds(('yes a1\nno a2 "did not move"', True, 3), ("yes goal", True, 6))
        async with asyncio.timeout(8):
            return await Checker(model).check(BEFORE, AFTER, STEPS, "move it", seconds=8)

    assert run_virtual(main()) == {"a1": YES, "a2": Verdict("no", "did not move"), "goal": UNSURE}


def test_a_first_answer_that_comes_too_late_is_none():
    async def main():
        async with asyncio.timeout(8):
            await Checker(Holds(("yes goal", True, 9))).check(BEFORE, AFTER, {}, "move it", seconds=8)

    with pytest.raises(TimeoutError):
        run_virtual(main())


@pytest.mark.parametrize(
    ("text", "fits"),
    [
        ("yes a1\nyes goal", True),
        ('no a1 "It did not move"\nunsure goal', True),
        ("yes a1", False),
        ("yes goal\nyes a1", False),
        ("yes a1\nyes a1\nyes goal", False),
        ("yes a1\nyes thewholequestisr", False),
        ("yes a1\nyes goal\n", False),
        ("yes a1 \nyes goal", False),
        ("yes a10\nyes goal", False),
        (f'no a1 "{"x" * 101}"\nyes goal', False),
    ],
)
def test_the_pattern_allows_every_label_once_and_in_order(text, fits):
    pattern = pattern_for(["a1", "goal"])
    assert (re.fullmatch(pattern, text) is not None) == fits
    assert "(?=" not in pattern
    assert "(?!" not in pattern
