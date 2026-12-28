"""The command: which models it makes, that nothing paid for is asked without a yes, and what it writes."""

import json
import tomllib
from pathlib import Path

import pytest

from bench.modeleval import cli, config
from bench.modeleval.cases import DEFAULT, load
from bench.modeleval.config import BadConfig, ModelConfig, Purse, build, estimate, read_config
from bench.modeleval.doubles import right
from bench.modeleval.run import Price, run_model, summarise
from maximus_server.models.hosted import HostedModel
from maximus_server.models.making import HostedInPixels
from maximus_server.models.vllm import VllmModel
from maximus_server.testing.virtual import run_virtual

HOSTED = """
[[model]]
name = "small"
provider = "openrouter"
model = "maker/small"
providers = "maker/fp8"
thinking = "none"
usd_per_m_input = 0.1
usd_per_m_output = 0.4

[[model]]
name = "deep"
provider = "openrouter"
model = "maker/deep"
providers = "maker/fp8"
thinking = "low"
roles = ["action"]

[[pair]]
fast = "small"
deep = "deep"
rule = "unsure"
"""
LOCAL = """
[[model]]
name = "mine"
provider = "vllm"
model = "some/model"
url = "http://127.0.0.1:8000/v1"
"""
KEY = {"MAXIMUS_MODEL_KEY": "k" * 30}


def _file(tmp_path: Path, text: str) -> Path:
    file = tmp_path / "models.toml"
    file.write_text(text)
    return file


def _never(*_, **__):
    raise AssertionError("a model was made")


def test_a_dry_run_compares_scripted_models_and_a_pair(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "scripted" in out
    assert "Nothing here says anything about a real model" in out
    for name in ("scripted-small", "scripted-deep", "scripted-small, then scripted-deep if unsure"):
        assert f"| {name} |" in out
    assert "First steps right" in out
    assert "Verdicts right" in out


def test_a_dry_run_writes_both_reports(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--dry-run", "--out", str(tmp_path / "r")]) == 0
    about = json.loads((tmp_path / "r" / "report.json").read_text())
    assert about["case_set"] == {"name": "v1", "digest": load(DEFAULT).digest}
    assert about["scripted"] is True
    names = [one["name"] for one in about["models"]]
    assert names[:2] == ["scripted-small", "scripted-deep"]
    assert len(about["pairs"]) == 2
    one = about["models"][0]
    assert {
        "first_steps_right",
        "tasks_right",
        "wrong_steps",
        "duplicate_steps",
        "guidance_steps",
        "ttft_p50_s",
        "first_step_p50_s",
        "usd_per_task",
        "checks_right",
        "false_yes",
    } <= one["summary"].keys()
    assert len(one["questions"]) == sum(len(c.questions) for c in load(DEFAULT).cases)
    text = (tmp_path / "r" / "report.md").read_text()
    assert "scripted-deep" in text
    assert "What a pair would cost and save" in text


def test_nothing_goes_to_a_hosted_model_without_the_switch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "build", _never)
    assert cli.main(["--models", str(_file(tmp_path, HOSTED))], env=KEY) == 2
    out = capsys.readouterr().out
    assert "Nothing was sent" in out
    assert "--yes-spend" in out
    assert "small" in out
    assert "about $" in out
    assert "deep" in out
    assert "no price" in out


def test_the_switch_needs_a_limit_and_a_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "build", _never)
    file = str(_file(tmp_path, HOSTED))
    assert cli.main(["--models", file, "--yes-spend"], env=KEY) == 2
    assert "--budget" in capsys.readouterr().out
    assert cli.main(["--models", file, "--yes-spend", "--budget", "5"], env={}) == 2
    assert "MAXIMUS_MODEL_KEY" in capsys.readouterr().out


def test_an_estimate_above_the_limit_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "build", _never)
    file = str(_file(tmp_path, HOSTED))
    assert cli.main(["--models", file, "--yes-spend", "--budget", "0.0001"], env=KEY) == 2
    assert "more than the limit" in capsys.readouterr().out


def test_with_the_switch_the_models_are_asked_and_the_estimate_is_printed_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    made = []

    def scripted(model: ModelConfig, env, budget: float, out):
        made.append((model.name, budget, capsys.readouterr().out))
        return right(load(DEFAULT), name=model.name)

    monkeypatch.setattr(config, "build", scripted)
    monkeypatch.setattr(cli, "_run", run_virtual)
    args = ["--models", str(_file(tmp_path, HOSTED)), "--yes-spend", "--budget", "5", "--limit", "3"]
    assert cli.main([*args, "--out", str(tmp_path / "r")], env=KEY) == 0
    assert [(name, budget) for name, budget, _ in made] == [("small", 5.0), ("deep", 5.0)]
    assert "about $" in made[0][2]
    out = capsys.readouterr().out
    assert "| small |" in out
    assert "| small, then deep if unsure |" in out
    about = json.loads((tmp_path / "r" / "report.json").read_text())
    assert about["scripted"] is False
    assert len({q["case"] for q in about["models"][0]["questions"]}) == 3
    assert about["models"][1]["checks"] == []  # its roles


def test_a_model_on_this_computer_needs_no_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "build", lambda model, *_: right(load(DEFAULT), name=model.name))
    monkeypatch.setattr(cli, "_run", run_virtual)
    assert cli.main(["--models", str(_file(tmp_path, LOCAL)), "--limit", "2"], env={}) == 0


def test_models_are_made_by_the_servers_own_code(tmp_path: Path) -> None:
    small, deep = read_config(_file(tmp_path, HOSTED)).models
    assert small.hosted
    assert small.price == Price(0.1, 0.1, 0.4)
    assert deep.price is None
    model = build(small, KEY, 3.0, tmp_path)
    assert isinstance(model, HostedModel | HostedInPixels)
    assert model.name == "maker/small"
    assert not isinstance(model, HostedInPixels)
    assert model.spending.limits.session == 3.0
    assert model.spending.limits.in_all == 3.0
    (mine,) = read_config(_file(tmp_path, LOCAL)).models
    assert not mine.hosted
    assert isinstance(build(mine, {}, 0.0, tmp_path), VllmModel)


def test_a_model_server_elsewhere_counts_as_hosted(tmp_path: Path) -> None:
    (far,) = read_config(_file(tmp_path, LOCAL.replace("127.0.0.1", "gpu.example.com"))).models
    assert far.hosted


def test_a_models_file_is_read_as_the_server_reads_it(tmp_path: Path) -> None:
    file = Path(__file__).parents[2] / "deploy" / "models" / "inkling-2-small.json"
    text = f'[[model]]\nname = "ink"\nprovider = "openrouter"\nfile = "{file}"\n'
    (ink,) = read_config(_file(tmp_path, text)).models
    model = build(ink, KEY, 1.0, tmp_path)
    assert model.name == "thinkingmachines/inkling-2-small"
    assert isinstance(model, HostedInPixels)


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("", "no model"),
        ('[[model]]\nname = "a"\nprovider = "telepathy"\nmodel = "x/y"', "provider"),
        ('[[model]]\nname = "a"\nprovider = "vllm"\nmodel = "x/y"', "url"),
        (
            '[[model]]\nname = "a"\nprovider = "vllm"\nmodel = "x/y"\nurl = "http://h/v1"\ncolour = 1',
            "colour",
        ),
        ('[[model]]\nname = "a"\nprovider = "openrouter"\nmodel = "x/y"\nroles = ["sing"]', "roles"),
        (LOCAL + LOCAL, "twice"),
        (LOCAL + '[[pair]]\nfast = "mine"\ndeep = "other"\nrule = "unsure"', "other"),
        (LOCAL + '[[pair]]\nfast = "mine"\ndeep = "mine"\nrule = "mood"', "rule"),
        ("[[model", "cannot be read"),
    ],
)
def test_a_file_that_makes_no_sense_is_refused(tmp_path: Path, text: str, says: str) -> None:
    with pytest.raises(BadConfig, match=says):
        read_config(_file(tmp_path, text))


def test_the_command_says_what_is_wrong_with_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--models", str(_file(tmp_path, "[[model"))], env={}) == 2
    assert "cannot be read" in capsys.readouterr().out
    assert cli.main([], env={}) == 2
    assert "--dry-run" in capsys.readouterr().out


def test_the_estimate_counts_every_question_and_check() -> None:
    set_ = load(DEFAULT)
    (small,) = [m for m in read_config_text(HOSTED).models if m.name == "small"]
    about = estimate(set_, small)
    assert about.questions == sum(len(c.questions) for c in set_.cases) + len(set_.checks)
    assert about.input_tokens > 1000 * about.questions
    assert about.usd is not None
    assert about.usd > 0


def read_config_text(text: str):
    return config.config_from(tomllib.loads(text))


def test_a_purse_stops_the_run_when_the_limit_is_reached() -> None:
    set_ = load(DEFAULT)
    purse = Purse(0.01)
    ran = run_virtual(run_model("m", right(set_), set_, price=Price(5.0, 5.0, 5.0), purse=purse))
    stopped = [a for a in ran.asked if a.error]
    assert stopped
    assert all("limit" in a.error for a in stopped)
    assert not ran.asked[0].error
    assert purse.spent < 0.06  # at most one question over
    assert summarise(ran, set_).not_asked == len(stopped) + sum(bool(c.error) for c in ran.checked)


def test_the_example_file_can_be_read_and_names_models_that_have_a_file(tmp_path: Path) -> None:
    server = Path(__file__).parents[2]
    chosen = read_config(server / "bench" / "modeleval" / "models.example.toml")
    assert len(chosen.models) >= 3
    assert {pair.rule for pair in chosen.pairs} == {"unsure", "wrong"}
    for model in chosen.models:
        assert model.hosted
        assert model.file is not None
        assert build(model, KEY, 1.0, tmp_path).name  # the server's own code accepts it
