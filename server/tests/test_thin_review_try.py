"""The command that tries the reviewer with the paid model. Here, a made-up service answers it."""

import logging

import pytest

pytest.importorskip("PIL")

from maximus_server.models.making import hosted_from
from maximus_server.testing.service import KEY, Inside, MadeUpService
from maximus_server.thin import review_try
from maximus_server.thin.review_facts import question_about
from maximus_server.thin.review_samples import samples
from maximus_server.thin.reviewing import Judged

NAME, PROVIDER = "deepseek/deepseek-v4.1-flash-1214", "deepinfra/fp8"


@pytest.fixture
def env(tmp_path):
    return {"MAXIMUS_MODEL_KEY": KEY, "MAXIMUS_MODEL_SPENT_FILE": str(tmp_path / "spent.json")}


def service_that_says(answer, **more):
    return MadeUpService(then=answer, model=NAME, provider=PROVIDER, **more)


def run(service, monkeypatch, env, *args):
    def made(profile, hosted, url, key, **_):
        return hosted_from(profile, hosted, url, key, transport=Inside(service))

    monkeypatch.setattr(review_try, "hosted_from", made)
    return review_try.main(args, env=env)


def test_the_samples_are_small_and_each_expects_something():
    for sample in samples():
        talk = question_about(sample.look)
        assert 1 <= talk.pictures <= 3
        assert sample.right <= set(Judged)
        assert sample.look.latest.data.startswith(b"\x89PNG")
        assert len(sample.look.latest.data) < 100_000
    assert {judged for sample in samples() for judged in sample.right} == set(Judged)


def test_without_a_yes_nothing_is_asked(monkeypatch, env, capsys):
    service = service_that_says("finished")
    assert run(service, monkeypatch, {}) == 0
    assert run(service, monkeypatch, env) == 0
    assert (service.asked, service.looked) == ([], [])
    assert "USD" in (said := capsys.readouterr().out)
    assert "--ask" in said


def test_it_asks_each_one_with_little_thinking_and_says_what_was_right(monkeypatch, env, capsys):
    service = service_that_says('shown "all"\nfinished')
    assert run(service, monkeypatch, env, "--ask") == 1
    assert len(service.asked) == len(samples())
    assert {body["reasoning"]["effort"] for body in service.asked} == {"low"}
    said = capsys.readouterr().out
    right = sum(Judged.FINISHED in sample.right for sample in samples())
    assert f"{right} of {len(samples())} as expected" in said
    assert "spent" in said


def test_it_stops_at_its_limit(monkeypatch, env, capsys):
    service = service_that_says('shown "all"\nfinished', prices={"prompt": "0.001", "completion": "0.001"})
    assert run(service, monkeypatch, env, "--ask", "--most", "0.01") == 1
    assert service.asked == []
    assert "limit" in capsys.readouterr().out


@pytest.mark.parametrize("most", ["0", "2", "x"])
def test_the_limit_is_a_small_amount(monkeypatch, env, most):
    with pytest.raises(SystemExit):
        run(service_that_says("finished"), monkeypatch, env, "--ask", "--most", most)


def test_it_needs_a_key_and_never_shows_it(monkeypatch, env, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    service = service_that_says("finished")
    assert run(service, monkeypatch, {**env, "MAXIMUS_MODEL_KEY": ""}, "--ask") == 2
    run(service, monkeypatch, env, "--ask")
    out = capsys.readouterr()
    assert KEY not in out.out + out.err + caplog.text
