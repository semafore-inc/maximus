"""The command that tries with the paid model what words mean. Here, a made-up service answers it."""

import pytest

from maximus_server.models.making import hosted_from
from maximus_server.testing.service import KEY, Inside, MadeUpService
from maximus_server.thin import meaning_try
from maximus_server.thin.judging import about
from maximus_server.thin.meaning import RULES, read
from maximus_server.thin.meaning_samples import samples

NAME, PROVIDER = "deepseek/deepseek-v4.1-flash-1214", "deepinfra/fp8"


@pytest.fixture
def env(tmp_path):
    return {"MAXIMUS_MODEL_KEY": KEY, "MAXIMUS_MODEL_SPENT_FILE": str(tmp_path / "spent.json")}


def run(service, monkeypatch, env, *args):
    def made(profile, hosted, url, key, **_):
        return hosted_from(profile, hosted, url, key, transport=Inside(service))

    monkeypatch.setattr(meaning_try, "hosted_from", made)
    return meaning_try.main(args, env=env)


def test_each_sample_can_be_answered_rightly_and_gives_nothing_away():
    for sample in samples():
        assert sample.best in sample.right
        for line in sample.right:
            assert meaning_try.as_line(read(line)) == line
        asked = about(sample.scene)
        assert asked.read is read
        assert sample.scene.words.lower() not in RULES.lower()
    assert len(tuple(samples())) > 90


def test_without_a_yes_nothing_is_asked(monkeypatch, env, capsys):
    service = MadeUpService(then="me add", model=NAME, provider=PROVIDER)
    assert run(service, monkeypatch, env) == 0
    assert (service.asked, service.looked) == ([], [])
    assert "--ask" in capsys.readouterr().out


@pytest.mark.parametrize(("answer", "left"), [('me add "x"', False), ('me new "x"', True)])
def test_it_says_what_was_understood_and_what_was_left_by_mistake(monkeypatch, env, capsys, answer, left):
    service = MadeUpService(then=answer, model=NAME, provider=PROVIDER)
    assert run(service, monkeypatch, env, "--ask", "--most", "1") == 1
    said = capsys.readouterr().out
    right = sum(answer[:6] in sample.right for sample in samples())
    assert f"{right} of {len(service.asked)} understood" in said
    assert ("by mistake 0 times" in said) is not left


def test_it_stops_at_its_limit(monkeypatch, env, capsys):
    service = MadeUpService(
        then="me", model=NAME, provider=PROVIDER, prices={"prompt": "0.001", "completion": "0.001"}
    )
    assert run(service, monkeypatch, env, "--ask", "--most", "0.01") == 1
    assert service.asked == []
    assert "limit" in capsys.readouterr().out
