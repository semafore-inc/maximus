"""What may be spent on a hosted model, in a day and in a session."""

import json
import multiprocessing
import os
import stat

import pytest

from maximus_server.models import ModelError
from maximus_server.settings import BadSettings
from maximus_server.spending import Limits, Spending


class Days:
    def __init__(self, day="2026-12-25"):
        self.day = day

    def __call__(self):
        return self.day


def spending(day=1.0, session=1.0, file=None, today=None):
    return Spending(Limits(day, session), file, today=today or Days())


def test_what_a_question_did_cost_counts_and_not_what_was_set_aside():
    money = spending()
    account = money.session()
    hold = account.set_aside(0.9)
    assert (money.today, account.spent) == (0.9, 0.9)
    hold.settle(0.1)
    assert money.today == pytest.approx(0.1)
    assert account.spent == pytest.approx(0.1)
    account.set_aside(0.9)


def test_a_hold_is_settled_once():
    money = spending()
    hold = money.session().set_aside(0.5)
    hold.settle(0.2)
    hold.settle(0.0)
    assert money.today == pytest.approx(0.2)


def test_questions_at_the_same_time_cannot_pass_the_limit_together():
    account = spending(session=9).session()
    account.set_aside(0.6)
    with pytest.raises(ModelError) as refused:
        account.set_aside(0.6)
    assert not refused.value.again
    assert "today" in refused.value.tell.lower()


def test_the_limit_of_a_session_is_its_own():
    money = spending(day=10, session=1)
    first, second = money.session(), money.session()
    first.set_aside(0.8).settle(0.8)
    with pytest.raises(ModelError) as refused:
        first.set_aside(0.3)
    assert not refused.value.again
    assert "session" in refused.value.tell
    second.set_aside(0.3)
    assert money.today == pytest.approx(1.1)  # what was refused is not counted


def test_a_new_day_begins_at_zero_and_yesterdays_question_does_not_change_it():
    today = Days()
    money = spending(session=99, today=today)
    account = money.session()
    late = account.set_aside(0.9)
    today.day = "2026-12-26"
    account.set_aside(0.95).settle(0.95)
    late.settle(0.1)
    assert money.today == pytest.approx(0.95)


def test_a_new_start_knows_what_was_spent_and_what_was_still_open(tmp_path):
    file = tmp_path / "deep" / "spent.json"
    before = spending(file=file).session()
    before.set_aside(0.5).settle(0.2)
    before.set_aside(0.3)  # and then the server is gone
    after = spending(file=file)
    assert after.today == pytest.approx(0.5)
    with pytest.raises(ModelError):
        after.session().set_aside(0.6)
    assert json.loads(file.read_text())["day"] == "2026-12-25"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600


def _spend(file, times):
    account = spending(day=1000, session=1000, file=file).session()
    for _ in range(times):
        account.set_aside(0.5).settle(0.01)


def test_two_servers_with_one_file_share_the_limit(tmp_path):
    file = tmp_path / "spent.json"
    context = multiprocessing.get_context("spawn")
    both = [context.Process(target=_spend, args=(file, 100)) for _ in range(2)]
    for one in both:
        one.start()
    for one in both:
        one.join(60)
    assert [one.exitcode for one in both] == [0, 0]
    assert spending(day=1000, file=file).today == pytest.approx(2.0)


@pytest.mark.parametrize(
    "text",
    ["nonsense", "[]", "{}", '{"day": "2026-12-25", "usd": -1}', '{"day": "2026-12-25", "usd": NaN}',
     '{"day": "2026-12-25", "usd": true}', '{"day": 5, "usd": 1, "all": 1}',
     '{"day": "2026-12-25", "usd": 1}', '{"day": "2026-12-25", "usd": 1, "all": -1}'],
)  # fmt: skip
def test_a_file_that_makes_no_sense_is_no_empty_one(tmp_path, text):
    file = tmp_path / "spent.json"
    file.write_text(text)
    with pytest.raises(BadSettings, match=r"spent\.json"):
        spending(file=file)
    assert file.read_text() == text


def test_without_a_count_nothing_is_asked(tmp_path):
    file = tmp_path / "spent.json"
    account = spending(file=file).session()
    file.unlink()
    file.mkdir()
    with pytest.raises(ModelError) as refused:
        account.set_aside(0.1)
    assert not refused.value.again
    assert refused.value.tell


def test_a_count_that_fails_later_keeps_what_was_set_aside(tmp_path):
    file = tmp_path / "spent.json"
    account = spending(file=file).session()
    hold = account.set_aside(0.4)
    file.unlink()
    file.mkdir()
    hold.settle(0.1)
    assert account.spent == pytest.approx(0.4)


@pytest.mark.parametrize("most", [-1.0, float("nan"), float("inf")])
def test_an_amount_that_is_none_is_refused(most):
    with pytest.raises(ModelError):
        spending().session().set_aside(most)


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_a_folder_that_cannot_be_written_stops_the_start(tmp_path):
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(BadSettings):
            spending(file=tmp_path / "in" / "spent.json")
    finally:
        tmp_path.chmod(0o700)


def test_what_the_service_has_counted_counts_here_if_it_is_more():
    money = spending(day=1.0)
    money.at_least(0.8)
    money.at_least(0.3)
    assert money.today == 0.8
    with pytest.raises(ModelError):
        money.session().set_aside(0.3)


def test_a_file_that_is_gone_wrong_does_not_hide_behind_the_service(tmp_path):
    file = tmp_path / "spent"
    money = spending(file=file)
    file.write_text("x")
    money.at_least(0.1)
    with pytest.raises(ModelError):
        money.session().set_aside(0.1)


def test_the_limit_in_all_holds_over_days_and_new_starts(tmp_path):
    file, today = tmp_path / "spent.json", Days()

    def started():
        return Spending(Limits(day=1.0, session=9.0, in_all=1.5), file, today=today)

    started().session().set_aside(0.9).settle(0.8)
    today.day = "2026-12-26"
    again = started()
    assert (again.today, again.in_all) == (0.0, 0.8)
    again.session().set_aside(0.6)  # and then the server is gone
    last = started()
    assert last.in_all == pytest.approx(1.4)
    today.day = "2027-01-01"
    with pytest.raises(ModelError) as refused:
        last.session().set_aside(0.2)
    assert not refused.value.again
    assert "All the money" in refused.value.tell
    last.session().set_aside(0.05)


def test_what_is_settled_on_the_next_day_counts_in_all():
    today = Days()
    money = Spending(Limits(5.0, 5.0, 5.0), today=today)
    late = money.session().set_aside(1.0)
    today.day = "2026-12-26"
    late.settle(0.2)
    assert money.today == 0
    assert money.in_all == pytest.approx(0.2)


def test_a_question_that_is_still_open_counts_beside_what_the_service_has_counted():
    money = spending(day=9.0, session=9.0)
    hold = money.session().set_aside(1.0)
    money.at_least(3.0)
    assert money.today == pytest.approx(4.0)
    hold.settle(0.8)
    assert money.today == pytest.approx(3.8)


def test_deleting_the_file_while_the_server_runs_gives_nobody_the_money_again(tmp_path):
    file = tmp_path / "spent.json"
    account = spending(file=file, session=9).session()
    account.set_aside(0.9).settle(0.9)
    file.unlink()
    with pytest.raises(ModelError) as refused:
        account.set_aside(0.9)
    assert not refused.value.again
    assert not file.exists()


@pytest.mark.parametrize("before", ["", "older", "less"], ids=["empty", "an older one", "a smaller amount"])
def test_neither_does_changing_it(tmp_path, before):
    file = tmp_path / "spent.json"
    account = spending(file=file, session=9).session()
    old = file.read_text()
    account.set_aside(0.9).settle(0.9)
    less = json.dumps({**json.loads(file.read_text()), "usd": 0, "all": 0})
    file.write_text({"": "", "older": old, "less": less}[before])
    for _ in range(2):
        with pytest.raises(ModelError):
            account.set_aside(0.9)


def test_nor_does_a_new_file_of_another_server(tmp_path):
    file = tmp_path / "spent.json"
    account = spending(file=file, session=9).session()
    account.set_aside(0.9).settle(0.9)
    file.unlink()
    other = spending(file=file, session=9).session()
    for _ in range(5):
        other.set_aside(0.1).settle(0.01)
    with pytest.raises(ModelError):
        account.set_aside(0.5)
    other.set_aside(0.1)


def test_a_file_from_an_older_version_goes_on(tmp_path):
    file = tmp_path / "spent.json"
    file.write_text('{"day": "2026-12-25", "usd": 0.5, "all": 0.7}')
    money = spending(file=file)
    assert (money.today, money.in_all) == (0.5, 0.7)
    money.session().set_aside(0.4).settle(0.1)
    assert money.in_all == pytest.approx(0.8)


def test_what_the_service_said_about_yesterday_does_not_count_today():
    """The question was sent before midnight, and the answer came after it."""
    today = Days()
    money = spending(today=today)
    asked_on = money.day()
    today.day = "2026-12-26"
    money.at_least(0.9, asked_on)
    assert money.today == 0
    money.at_least(0.2, money.day())
    assert money.today == 0.2


def test_a_question_that_the_service_has_already_seen_does_not_add_up():
    """It may count twice, once. Too much is better than too little, but it must not grow with every look."""
    money = spending()
    said = 0.0
    for _ in range(10):
        hold = money.session().set_aside(0.05)
        said += 0.01  # the service has counted this one before it is settled here
        money.at_least(said)
        hold.settle(0.01)
        assert said <= money.today + 1e-9
        assert money.today <= said + 0.01 + 1e-9


def test_a_count_can_change_while_it_is_open():
    money = spending()
    account = money.session()
    hold = account.set_aside(0.5)
    hold.count(0.01)
    assert (money.today, account.spent) == (pytest.approx(0.01), pytest.approx(0.01))
    money.at_least(0.3)  # the service has not seen it yet
    assert money.today == pytest.approx(0.31)
    hold.settle(0.2)
    assert account.spent == pytest.approx(0.2)
    hold.count(0.9)
    assert account.spent == pytest.approx(0.2)


@pytest.mark.parametrize("limits", [{"session": 1.0, "day": 9}, {"session": 9, "day": 1.0}])
def test_what_nobody_knows_yet_is_no_limit_that_is_used_up(limits):
    money = spending(**limits)
    account = money.session()
    account.set_aside(0.3).settle(0.3)
    hold = account.set_aside(0.6)
    hold.doubt()
    with pytest.raises(ModelError) as refused:
        account.set_aside(0.5)
    assert "not answering" in refused.value.tell
    with pytest.raises(ModelError) as refused:  # there would be no room for this one either way
        account.set_aside(0.9)
    assert "limit" in refused.value.tell
    hold.settle(0.6)
    with pytest.raises(ModelError) as refused:
        account.set_aside(0.5)
    assert "limit" in refused.value.tell


def test_a_file_that_somebody_has_formatted_keeps_no_tail(tmp_path):
    file = tmp_path / "spent.json"
    spending(file=file).session().set_aside(0.3).settle(0.25)
    file.write_text(json.dumps(json.loads(file.read_text()), indent=40))
    assert file.stat().st_size > 160
    again = spending(file=file)
    again.session().set_aside(0.3).settle(0.25)
    assert spending(file=file).today == pytest.approx(0.5)
