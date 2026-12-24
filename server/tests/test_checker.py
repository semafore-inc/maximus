from maximus_server.checker import Checker, Verdict
from maximus_server.models.scripted import ScriptedModel
from maximus_server.seeing import Frame
from maximus_server.testing.virtual import run_virtual

BEFORE = Frame(1, 0, 1, "image/png", b"before")
AFTER = Frame(2, 9, 1, "image/png", b"after")


def check(answer, before=BEFORE, after=AFTER, goal="move it"):
    model = ScriptedModel([answer])
    got = run_virtual(Checker(model).check(before, after, {"a1": 'click "Bar"', "a2": "scroll"}, goal))
    return got, model


def test_verdicts():
    got, model = check('yes a1\nno a2 "It did not move"\nunsure goal')
    assert got == {"a1": Verdict("yes"), "a2": Verdict("no", "It did not move"), "goal": Verdict("unsure")}
    asked = model.asked[0].messages[-1]
    assert [p.number for p in asked.parts if not isinstance(p, str)] == [1, 2]


def test_anything_unclear_is_unsure():
    got, _ = check("Yes, a1 worked!\nyes a9\nprobably a2")
    assert {v.answer for v in got.values()} == {"unsure"}
    assert set(got) == {"a1", "a2", "goal"}


def test_the_first_answer_counts():
    got, _ = check("no goal\nyes goal")
    assert got["goal"].answer == "no"


def test_two_equal_pictures_confirm_nothing_and_ask_nobody():
    got, model = check("yes a1", after=Frame(2, 9, 1, "image/png", b"before"))
    assert got["a1"].answer == "unsure"
    assert model.asked == []
