"""Asking a model the cases, and what is counted. All models here follow a script."""

import pytest

from bench.modeleval.audio import Clip, ScriptedAudioModel, without_words
from bench.modeleval.cases import Case, CaseSet, CheckCase, Question, first_question
from bench.modeleval.doubles import KnowsCases, right, small
from bench.modeleval.pair import RULES, together
from bench.modeleval.run import Price, run_model, summarise
from maximus_server.controls import Control
from maximus_server.conversation import Picture
from maximus_server.models import End, ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.seeing import Frame
from maximus_server.testing.virtual import run_virtual

BAR = 'click 300 200 radio_button "Bar"'
SAVE = 'click 850 900 button "Save"'
CONTROLS = (Control("Bar", "radio_button", 300, 200), Control("Save", "button", 850, 900))


def _frame(number: int, data: bytes = b"") -> Frame:
    return Frame(number, 0, 1, "image/png", data or b"picture %d" % number)


def _next(question: Question, number: int, answer: str) -> Question:
    """The question after the accepted answer was written and a new picture came."""
    frame = _frame(number)
    talk = question.conversation.add("assistant", question.answer).add(
        "user", f"picture {number}:", Picture(number, frame.media_type, frame.data)
    )
    return Question(talk, question.max_tokens, answer)


def cases() -> CaseSet:
    chart = first_question("make this a bar chart and save it", _frame(1), CONTROLS, answer=BAR)
    saved = _next(chart, 2, f"{SAVE}\ndone")
    over = _next(saved, 3, "done")
    undo = first_question("undo that", _frame(1), CONTROLS, answer="key cmd+z\ndone")
    where = first_question("where is the save button", _frame(1), CONTROLS, answer='point 850 900 "Save"')
    return CaseSet(
        "test",
        (
            Case("chart", "test", "act", "make this a bar chart and save it", False, (chart, saved, over)),
            Case("undo", "test", "act", "undo that", False, (undo,)),
            Case("where", "test", "guide", "where is the save button", False, (where,)),
        ),
        (
            CheckCase(
                "worked", "test", _frame(1), _frame(2), (("a1", 'click "Bar"'),), "make this a bar chart",
                (("a1", True), ("goal", True)),
            ),
            CheckCase(
                "did not", "test", _frame(1), _frame(3), (("a1", 'click "Bar"'),), "make this a bar chart",
                (("a1", False), ("goal", False)),
            ),
        ),
    )  # fmt: skip


def _run(model, name: str = "m", **more):
    return run_virtual(run_model(name, model, cases(), **more))


def test_a_model_that_knows_the_answers_gets_everything_right() -> None:
    all_of = summarise(_run(right(cases())), cases())
    assert (all_of.tasks, all_of.first_steps_right, all_of.tasks_right) == (2, 2, 2)
    assert (all_of.wrong_steps, all_of.duplicate_steps, all_of.guidance_steps) == (0, 0, 0)
    assert (all_of.check_items, all_of.checks_right, all_of.false_yes) == (4, 4, 0)
    assert all_of.worked_right == (2, 2)
    assert all_of.not_worked_right == (2, 2)


def test_wrong_and_duplicate_steps_are_counted_and_the_task_is_not_right() -> None:
    script = ScriptedModel(['click 400 200 radio_button "Pie"', f"{BAR}\n{SAVE}", "done", "key cmd+z"])
    all_of = summarise(_run(script, roles=("action",)), cases())
    assert (all_of.first_steps_right, all_of.tasks_right) == (1, 1)
    assert (all_of.wrong_steps, all_of.duplicate_steps) == (1, 1)


def test_steps_for_a_request_to_be_shown_are_counted_apart() -> None:
    script = ScriptedModel([BAR, f"{SAVE}\ndone", "done", "key cmd+z", SAVE])
    all_of = summarise(_run(script, roles=("action",)), cases())
    assert (all_of.guidance_cases, all_of.guidance_steps) == (1, 1)
    assert all_of.tasks_right == 2  # it is no task


def test_times_run_from_the_question_to_the_first_piece_and_the_first_whole_step() -> None:
    script = ScriptedModel([f'title "Chart"\n{BAR}\nkey cmd+s'], first=0.5, per_piece=0.1, piece_chars=1000)
    one = _run(script, roles=("action",)).asked[0]
    assert one.ttft_s == pytest.approx(0.6)
    assert one.first_step_s == pytest.approx(0.6)
    slow = ScriptedModel([f"wait\n{BAR}\n"], first=0.5, per_piece=0.1, piece_chars=1)
    one = _run(slow, roles=("action",)).asked[0]
    assert one.ttft_s == pytest.approx(0.6)
    assert one.first_step_s == pytest.approx(0.5 + 0.1 * len(f"wait\n{BAR}\n"))
    assert one.total_s >= one.first_step_s


def test_an_answer_without_a_step_has_no_time_for_one() -> None:
    assert _run(ScriptedModel(["wait"]), roles=("action",)).asked[0].first_step_s is None


class _Counts(ScriptedModel):
    async def stream(self, conversation, *, max_tokens):
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            yield End(True, 2000, 500, 10) if isinstance(piece, End) else piece


def test_tokens_and_cost_come_from_what_the_model_server_counted() -> None:
    ran = _run(_Counts([BAR]), roles=("action",), price=Price(1.0, 0.1, 4.0))
    one = ran.asked[0]
    assert (one.prompt_tokens, one.cached_tokens, one.output_tokens, one.estimated) == (2000, 500, 10, False)
    assert one.usd == pytest.approx((1500 * 1.0 + 500 * 0.1 + 10 * 4.0) / 1e6)
    all_of = summarise(ran, cases())
    assert all_of.usd_per_task == pytest.approx(sum(a.usd for a in ran.asked if a.case != "where") / 2)


def test_without_counts_the_tokens_are_estimates_and_say_so() -> None:
    one = _run(ScriptedModel([BAR]), roles=("action",)).asked[0]
    assert one.estimated
    assert one.prompt_tokens > 1000
    assert one.output_tokens > 0
    assert one.usd is None


def test_a_model_that_fails_is_counted_and_the_run_goes_on() -> None:
    ran = _run(ScriptedModel([ModelError("it is away"), f"{SAVE}\ndone"], then="done"), roles=("action",))
    assert ran.asked[0].error == "it is away"
    assert not ran.asked[0].judged.right
    assert ran.asked[1].judged.right
    assert summarise(ran, cases()).errors == 1


def test_a_checker_that_says_yes_to_everything_is_caught() -> None:
    ran = _run(ScriptedModel(then="yes a1\nyes goal"), roles=("check",))
    all_of = summarise(ran, cases())
    assert not ran.asked
    assert (all_of.checks_right, all_of.false_yes, all_of.false_no) == (2, 2, 0)
    assert all_of.worked_right == (2, 2)
    assert all_of.not_worked_right == (0, 2)


def test_a_check_is_timed_and_counted_too() -> None:
    ran = _run(ScriptedModel(then="yes a1\nyes goal", first=1.0), roles=("check",))
    assert ran.checked[0].total_s == pytest.approx(1.0)
    assert ran.checked[0].prompt_tokens > 2000


# ---- a small model first, and a stronger one only if needed ----------------------------------------


def _pair(rule: str):
    fast = _run(small(cases(), first=0.2), "fast", price=Price(0.1, 0.1, 0.4))
    deep = _run(right(cases(), first=1.0), "deep", price=Price(2.0, 2.0, 8.0))
    return fast, deep, together(fast, deep, rule)


def test_the_stronger_model_is_asked_only_where_the_rule_says() -> None:
    fast, deep, both = _pair("unsure")
    unsure = [a.judged.unsure for a in fast.asked]
    assert any(unsure)
    assert not all(unsure)
    assert [a.second for a in both.asked] == unsure
    for one, quick, strong in zip(both.asked, fast.asked, deep.asked, strict=True):
        if one.second:
            assert one.judged == strong.judged
            assert one.usd == pytest.approx(quick.usd + strong.usd)
            assert one.total_s == pytest.approx(quick.total_s + strong.total_s)
            assert one.ttft_s == pytest.approx(quick.total_s + strong.ttft_s)
        else:
            assert one == quick


def test_a_pair_costs_less_than_the_stronger_model_and_is_right_more_often_than_the_small_one() -> None:
    fast, deep, both = _pair("wrong")
    set_ = cases()
    assert summarise(both, set_).tasks_right == summarise(deep, set_).tasks_right == 2
    assert summarise(fast, set_).tasks_right < 2
    costs = [summarise(run, set_).usd_per_task or 0 for run in (fast, both, deep)]
    assert 0 < costs[0] < costs[1] < costs[2]
    assert 0 < summarise(both, set_).second_share < 1


def test_the_rules_are_stated_and_an_unknown_one_is_refused() -> None:
    assert set(RULES) == {"unsure", "wrong"}
    assert all(RULES.values())
    fast, deep, _ = _pair("unsure")
    with pytest.raises(ValueError, match="unsure, wrong"):
        together(fast, deep, "mood")


def test_checks_are_paired_too() -> None:
    fast = _run(ScriptedModel(then="unsure a1\nunsure goal"), "fast", roles=("check",))
    deep = _run(right(cases()), "deep", roles=("check",))
    both = together(fast, deep, "unsure")
    assert all(c.second for c in both.checked)
    assert summarise(both, cases()).checks_right == 4


# ---- models that hear --------------------------------------------------------------------------


def test_a_model_that_hears_gets_the_sound_in_place_of_the_words() -> None:
    spoken = cases().cases[1].questions[0]
    clip = Clip("audio/wav", b"RIFF made up")
    heard = CaseSet(
        "sound", (Case("undo", "test", "act", "undo that", True, (spoken.with_audio(clip),)),), ()
    )
    model = ScriptedAudioModel(["key cmd+z\ndone"])
    ran = run_virtual(run_model("ears", model, heard, roles=("action",)))
    assert ran.asked[0].judged.right
    assert ran.asked[0].heard
    ((talk, clips),) = model.heard
    assert clips == (clip,)
    assert "undo that" not in "\n".join(m.text for m in talk.messages)
    assert talk.pictures == spoken.conversation.pictures


def test_a_case_without_sound_is_left_out_for_a_model_that_hears_and_counted() -> None:
    model = ScriptedAudioModel([])
    ran = _run(model, roles=("action",))
    assert not ran.asked
    assert ran.no_audio == 3
    assert not model.heard
    assert not model.asked
    assert summarise(ran, cases()).no_audio == 3


def test_the_words_are_taken_out_and_everything_else_stays() -> None:
    talk = cases().cases[0].questions[1].conversation
    quiet = without_words(talk)
    text = "\n".join(m.text for m in quiet.messages)
    assert "bar chart" not in text.split("picture 1:")[1]
    assert "picture 2:" in text
    assert quiet.pictures == talk.pictures
    assert quiet.messages[0] == talk.messages[0]
    assert [m.role for m in quiet.messages] == [m.role for m in talk.messages]


def test_the_double_answers_by_the_question_and_not_by_its_turn() -> None:
    set_ = cases()
    model = KnowsCases(set_)
    last = set_.cases[0].questions[2]

    async def ask() -> str:
        return "".join([p async for p in model.stream(last.conversation, max_tokens=9) if isinstance(p, str)])

    assert run_virtual(ask()) == "done"


class _Account:
    spent = 0.0


class _Paid(ScriptedModel):
    """As the server's client for a hosted model: it counts what each question costs by itself."""

    def __init__(self, answers) -> None:
        super().__init__(answers)
        self.account = _Account()

    async def stream(self, conversation, *, max_tokens):
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            yield piece
        self.account.spent += 0.25


def test_what_the_servers_own_client_counted_is_the_cost_whatever_the_price_says() -> None:
    ran = _run(_Paid([BAR]), roles=("action",), price=Price(1.0, 1.0, 1.0))
    assert [a.usd for a in ran.asked[:2]] == [0.25, 0.25]
