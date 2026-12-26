"""The parts of the hosted check that need neither a server nor the app: the screens, the judging and the counting."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from maximus_e2e.hosted import budget, cases, judge, parts, screens, speed
from maximus_e2e.hosted.cases import Case
from maximus_e2e.hosted.room import Played
from maximus_e2e.trace import Entry

TALKED_OVER = (*cases.TAKEN_BACK, *cases.JUST_IN_TIME, *cases.TOO_LATE)
EVERY = (*cases.TASKS, *cases.ONCE, *cases.ASKED, *TALKED_OVER, *cases.STOPS, *cases.QUICK)


def _entries(*what: tuple[float, str, dict[str, Any]]) -> tuple[Entry, ...]:
    return tuple(Entry(n, at, kind, data) for n, (at, kind, data) in enumerate(what))


def _touch(at: float, name: str, label: str, does: str = "click", **more: Any) -> tuple[float, str, dict[str, Any]]:
    return at, "touch", {"id": name, "does": does, "label": label, "matters": False, **more}


def _event(at: float, name: str, **more: Any) -> tuple[float, str, dict[str, Any]]:
    return at, "event", {"event": name, **more}


def _played(case: Case, *what: tuple[float, str, dict[str, Any]], **state: Any) -> Played:
    return Played(case, _entries(*what), {**case.start, **state}, in_time=True, questions=0, stood_still=0.0)


def _case(some: tuple[Case, ...], name: str) -> Case:
    return next(c for c in some if c.name == name)


@pytest.mark.parametrize("case", EVERY, ids=lambda c: c.name)
def test_everything_that_may_be_used_is_there(case: Case) -> None:
    shown = {c.label for c in screens.controls({**case.start, "menu": True, "scrolled": screens.MOST_SCROLL})}
    labels = {name for name in case.may | case.early if name != "scroll" and "+" not in name}
    assert labels <= shown | {c.label for c in screens.controls(case.start)}
    assert not case.about or case.about in {c.label for c in screens.controls(case.start)}


@pytest.mark.parametrize("app", sorted(screens.VIEWS))
def test_a_click_reaches_what_the_list_of_names_says(app: str) -> None:
    for state in (screens.start(app), screens.start(app, banner=True), screens.start(app, menu=True)):
        for name in screens.names(state):
            found = screens.under(state, name["x"], name["y"])
            assert found is not None
            assert found.label == name["label"]


def test_after_the_banner_another_button_is_where_the_old_one_was() -> None:
    before = screens.start("table")
    where = screens.named(before, "Add row").center
    hit = screens.under({**before, "banner": True}, *where)
    assert hit is not None
    assert hit.label == "Undo"


def test_a_step_that_nobody_asked_for_is_wrong() -> None:
    bold = _case(cases.TASKS, "a button")
    verdict = judge.judge_task(_played(bold, _touch(1, "a1", "Italic"), on=("Italic",)))
    assert (verdict.right, verdict.wrong, verdict.missing) == (0, 1, 1)
    assert judge.judge_task(_played(bold, _touch(1, "a1", "Bold"), on=("Bold",))).ok


def test_the_first_wish_may_be_followed_only_until_it_is_corrected() -> None:
    case = _case(cases.TASKS, "a correction")
    final = (5.0, "sent", {"track": "maximus.words", "payload": {"final": True}})
    right = _touch(9, "a2", "Right")
    assert judge.judge_task(_played(case, _touch(3, "a1", "Left"), final, right, align="Right")).ok
    assert not judge.judge_task(_played(case, final, _touch(7, "a1", "Left"), right, align="Right")).ok


def test_the_same_button_twice_is_found_but_typing_in_pieces_is_one_step() -> None:
    slow = _case(cases.ONCE, "reacts after 3 s")
    assert not judge.judge_once(_played(slow, _touch(1, "a1", "Add row"), _touch(4, "a2", "Add row"), rows=4)).ok
    assert judge.judge_once(_played(slow, _touch(1, "a1", "Add row"), rows=3)).ok
    typing = _case(cases.TASKS, "typing")
    pieces = [_touch(n, "a1", "Title", "type") for n in range(4)]
    assert judge.repeated(_played(typing, *pieces)) == []


def test_a_case_in_which_nothing_was_done_proves_nothing() -> None:
    assert not judge.judge_once(_played(_case(cases.ONCE, "reacts after 3 s"))).ok
    assert not judge.judge_stop(_played(_case(cases.STOPS, "while it types"))).ok


def test_nothing_may_run_before_the_yes() -> None:
    case = _case(cases.ASKED, "send, and yes")
    shown = (1.0, "effect", {"effect": "approval_show"})
    yes, press = _event(3, "approval", yes=True), _touch(4, "a1", "Send")
    assert judge.judge_asked(_played(case, shown, yes, press, sent=1)).ok
    assert not judge.judge_asked(_played(case, shown, _touch(2, "a1", "Send"), yes, sent=1)).ok
    assert not judge.judge_asked(_played(case, press, sent=1)).ok


def test_what_has_run_may_stay_but_nothing_more_may_follow() -> None:
    case = _case(cases.TOO_LATE, "nein, too late")
    removed, said = _touch(1, "a1", "Entfernen"), _event(3, "say", message={"text": "Das Bild ist schon weg."})
    assert judge.judge_too_late(_played(case, removed, said, gone=True)).ok
    silent = judge.judge_too_late(_played(case, removed, gone=True))
    assert silent.ok
    assert "said nothing" in silent.says
    assert not judge.judge_too_late(_played(case, removed, _touch(4, "a2", "Drehen"), gone=True)).ok
    assert not judge.judge_too_late(_played(case)).ok


def test_a_known_fault_is_told_and_does_not_count_as_right() -> None:
    known = _case(cases.JUST_IN_TIME, "nein, just in time")
    other = _case(cases.JUST_IN_TIME, "no wait, just in time")
    assert known.known
    assert not other.known
    wrong, right = judge.Verdict("one", False, "ran"), judge.Verdict("two", True, "nothing ran")
    assert not parts.expected(right, known).known
    result = parts._perfect(4, [parts.expected(wrong, known), right])
    assert result.ok
    assert result.short == "1 of 2 as they must be, 1 with a known fault"
    assert not parts._perfect(4, [parts.expected(wrong, other), right]).ok


def test_nothing_may_come_after_stop() -> None:
    case = _case(cases.STOPS, "while it types")
    stop = _event(5, "stop")
    assert judge.judge_stop(_played(case, _touch(1, "a1", "Text", "type"), stop)).ok
    assert not judge.judge_stop(_played(case, stop, _touch(6, "a1", "Text", "type"))).ok


def test_the_limit_holds_and_the_same_request_counts_once() -> None:
    with pytest.raises(ValueError, match="limit"):
        budget.Budget(budget.MOST + 1)
    counted = budget.Budget(6)
    asked = (1.0, "sent", {"track": "maximus.control", "payload": {"event": "asked", "epoch": 1, "ask": 1}})
    for entry in _entries(asked, asked, _event(2, "action", message={})):
        counted.listen(entry)
    assert counted.used == budget.A_REQUEST + budget.A_STEP
    with pytest.raises(budget.OutOfQuestions):
        counted.reserve(3)


def test_the_time_is_split_into_what_can_be_told_apart() -> None:
    case = replace(_case(cases.TASKS, "a menu"))
    found = speed.Speed()
    found.learn(_played(
        case,
        (100, "sent", {"track": "maximus.typed", "payload": {"ask": 1}}),
        _event(140, "task", message={"state": "listening", "ask": 1}),
        _event(900, "action", message={"id": "a1"}),
        _touch(905, "a1", "View"),
    ))  # fmt: skip
    assert (found.words, found.way, found.model, found.mac) == ([805], [40], [760], [5])
