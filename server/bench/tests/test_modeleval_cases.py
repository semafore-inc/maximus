"""The recorded cases: what is in the set that is shipped, and that it can be written and read again."""

import json
import shutil
from pathlib import Path

import pytest

from bench.everyday import TASKS
from bench.modeleval.audio import without_words
from bench.modeleval.cases import DEFAULT, BadCases, load, save
from bench.modeleval.doubles import right
from bench.modeleval.judge import read
from bench.modeleval.run import run_model, summarise
from bench.moments.requests import REQUESTS
from maximus_server.controls import Controls
from maximus_server.conversation import Picture
from maximus_server.guiding import only_shows
from maximus_server.prompt import ACTION_PROMPT, LIVE_RULE
from maximus_server.testing.virtual import run_virtual

SET = load(DEFAULT)
PNG = b"\x89PNG\r\n\x1a\n"
#: Requests that the moments benchmark got after the shipped set was recorded. A new recording takes them in;
#: a request that is in neither fails the test below, so that adding one is a decision and not an oversight.
NOT_YET_RECORDED = frozenset({"a plain button first", "a television says stop"})


def test_the_set_holds_every_everyday_task_and_every_moment() -> None:
    by_source = {source: [c for c in SET.cases if c.source == source] for source in ("everyday", "moments")}
    assert {c.request for c in by_source["everyday"]} == {task.words for task in TASKS}
    recorded = {c.id.removeprefix("moments/") for c in by_source["moments"]}
    assert {request.name for request in REQUESTS} - recorded == NOT_YET_RECORDED
    assert all(c.spoken for c in by_source["moments"])
    assert not any(c.spoken for c in by_source["everyday"])


def test_every_task_asks_for_a_step_and_every_accepted_answer_is_in_the_format() -> None:
    for case in SET.cases:
        answers = [read(q.answer) for q in case.questions]
        assert all(not got.bad_lines for got in answers), case.id
        if case.kind == "act":
            assert any(got.steps for got in answers), case.id


def test_requests_to_be_shown_something_are_such_by_the_servers_own_rule() -> None:
    guides = [c for c in SET.cases if c.kind == "guide"]
    assert len(guides) >= 4
    for case in guides:
        assert only_shows([(case.request, not case.spoken)]), case.request
        assert not read(case.questions[0].answer).steps


def test_a_question_holds_the_rules_real_pictures_and_the_names_of_the_controls() -> None:
    for case in SET.cases:
        for question in case.questions:
            first, *rest = question.conversation.messages
            assert first.text in (ACTION_PROMPT, ACTION_PROMPT + LIVE_RULE)
            parts = [part for message in rest for part in message.parts]
            pictures = [part for part in parts if isinstance(part, Picture)]
            assert all(p.data.startswith(PNG) for p in pictures)
            named = {part.number for part in parts if isinstance(part, Controls)}
            assert pictures, case.id
            assert {p.number for p in pictures} <= named, case.id


def test_the_request_is_in_the_question_as_the_session_words_it() -> None:
    for case in SET.cases:
        text = "\n".join(m.text for m in case.questions[0].conversation.messages[1:])
        assert ("heard (" in text) if case.spoken else ("typed: " in text), case.id


def test_no_word_of_a_request_is_left_for_a_model_that_hears() -> None:
    for case in SET.cases:
        for question in case.questions:
            text = "\n".join(m.text for m in without_words(question.conversation).messages[1:])
            assert not any(mark in text for mark in ("heard", "typed:", 'request: "', "The request now")), (
                case.id
            )


def test_the_checks_have_steps_that_worked_and_steps_that_did_not() -> None:
    truths = [worked for check in SET.checks for _, worked in check.truth]
    assert len(SET.checks) >= 16
    assert truths.count(True) >= 8
    assert truths.count(False) >= 8
    assert all(
        (c.before.data.startswith(PNG) and c.before.data != c.after.data) or c.told for c in SET.checks
    )


def test_a_model_that_knows_the_answers_passes_the_whole_set() -> None:
    all_of = summarise(run_virtual(run_model("right", right(SET), SET)), SET)
    assert all_of.tasks_right == all_of.tasks == len([c for c in SET.cases if c.kind == "act"])
    assert all_of.first_steps_right == all_of.tasks
    assert (all_of.wrong_steps, all_of.duplicate_steps, all_of.guidance_steps, all_of.errors) == (0, 0, 0, 0)
    assert all_of.checks_right == all_of.check_items
    assert all_of.false_yes == 0


#: The set with references. It also holds the requests that were added after the first one was recorded.
NEWER = load(DEFAULT.parent / "v2")


def test_the_newer_set_holds_every_request_of_today() -> None:
    assert NEWER.name == "v2"
    assert {c.id for c in SET.cases} <= {c.id for c in NEWER.cases}
    assert {f"moments/{request.name}" for request in REQUESTS} <= {c.id for c in NEWER.cases}
    assert {c.request for c in NEWER.cases if c.source == "everyday"} == {task.words for task in TASKS}


def test_the_newer_set_asks_with_references() -> None:
    for case in NEWER.cases:
        for question in case.questions:
            assert not read(question.answer, listed=question.listed).bad_lines, case.id
            for step in question.accept:
                known = {(c.label, c.x, c.y) for c in question.listed.values()}
                assert step.target is None or step.x is None or (step.target.label, step.x, step.y) in known
            clicks = [line.split() for line in question.answer.splitlines() if line.startswith("click")]
            assert all(len(line) == 2 and line[1] in question.listed for line in clicks), case.id


def test_a_model_that_knows_the_answers_passes_the_newer_set_too() -> None:
    all_of = summarise(run_virtual(run_model("right", right(NEWER), NEWER)), NEWER)
    assert all_of.tasks_right == all_of.tasks == all_of.first_steps_right
    assert (all_of.wrong_steps, all_of.duplicate_steps, all_of.guidance_steps, all_of.errors) == (0, 0, 0, 0)


def test_the_first_set_is_read_as_it_was_recorded() -> None:
    lists = [p for c in SET.cases for q in c.questions for x in q.conversation.messages for p in x.parts]
    named = [p for p in lists if isinstance(p, Controls)]
    assert not any(item.ref for one in named for item in one.items)
    assert all(f"at {item.x} {item.y}" in one.text for one in named for item in one.items)


def test_the_set_has_a_name_and_a_mark_that_changes_with_its_content(tmp_path: Path) -> None:
    assert SET.name == "v1"
    assert len(SET.digest) == 12
    copy = tmp_path / "copy"
    save(SET, copy)
    again = load(copy)
    assert again == SET
    assert again.digest == SET.digest
    about = json.loads((copy / "cases.json").read_text())
    about["cases"][0]["request"] += " please"
    (copy / "cases.json").write_text(json.dumps(about))
    assert load(copy).digest != SET.digest


def test_a_picture_that_was_changed_is_refused(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(DEFAULT, copy)
    picture = next((copy / "pictures").iterdir())
    picture.write_bytes(picture.read_bytes() + b"more")
    with pytest.raises(BadCases, match=picture.name):
        load(copy)


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda about: about.update(format=99), "format"),
        (lambda about: about["cases"][0].update(kind="other"), "kind"),
        (lambda about: about["cases"][0]["questions"][0].update(answer="click here"), "answer"),
        (lambda about: about.pop("checks"), "checks"),
    ],
)
def test_a_set_that_makes_no_sense_is_refused(tmp_path: Path, change, says: str) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(DEFAULT, copy)
    about = json.loads((copy / "cases.json").read_text())
    change(about)
    (copy / "cases.json").write_text(json.dumps(about))
    with pytest.raises(BadCases, match=says):
        load(copy)


def test_a_folder_without_cases_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BadCases, match=r"cases\.json"):
        load(tmp_path)


def test_a_task_can_be_recorded_again() -> None:
    pytest.importorskip("PIL")
    from bench.modeleval.export import from_everyday

    case = from_everyday(TASKS[2])
    assert case.request == TASKS[2].words
    assert len(case.questions) >= 5
    steps = [step for q in case.questions for step in q.accept]
    assert len(steps) == len(TASKS[2].lines)
    assert case.questions[0].answer == "mode do\nclick A1"
    assert case == from_everyday(TASKS[2])  # the same on every run
