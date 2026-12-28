import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parents[1]
sys.path[:0] = [str(HERE / "models"), str(HERE)]
import fetch  # noqa: E402
import pin  # noqa: E402

import release  # noqa: E402
from maximus_hosting.config import Hosting  # noqa: E402

MODELS = sorted(p.stem for p in (HERE / "models").glob("*.json"))


@pytest.mark.parametrize("model", MODELS)
def test_every_model_makes_an_app(model, tmp_path):
    whole, source = release.app(model, places=6, warm=0, most=1)
    release.assemble(whole, source, model, tmp_path)
    app = json.loads((tmp_path / "app.json").read_text())
    assert (tmp_path / "app.json").stat().st_size < 64 * 1024
    assert app["network"] == "none"
    assert app["observe"] == {"capture": "off"}
    assert app["process"] == {"strict": True}
    assert "learn" not in app
    env = dict(line.split("=", 1) for line in app["env"])
    assert env["MAXIMUS_PLACES"] == str(app["sessions_per_replica"]) == "6"
    assert env["MAXIMUS_WEIGHTS"] == app["artifacts"]["mount_path"]
    # The platform gives 5 s, and the front must be ready to say so before the platform gives up.
    assert float(env["MAXIMUS_STOP_SECONDS"]) < 5
    assert float(env["MAXIMUS_READY_SECONDS"]) < app["health"]["startup_timeout_s"]
    assert re.fullmatch("[0-9a-f]{40}", source["huggingface"]["revision"])
    assert all(re.fullmatch("sha256:[0-9a-f]{64}", f["sha256"]) for f in app["artifacts"]["files"])
    about = json.loads((HERE / "models" / f"{model}.json").read_text())
    assert app["gpu"] == {"type": about["gpu"], "count": about["gpus"]}
    assert not [word for word in about["serve"] if "parallel-size" in word]  # it follows from "gpus"
    engine = about["engine"]
    assert re.fullmatch(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", engine)
    assert re.findall("^ARG ENGINE=(.*)$", (tmp_path / "Dockerfile").read_text(), re.MULTILINE) == [engine]
    assert (tmp_path / "src/maximus_server/app.py").is_file()
    assert (tmp_path / "deploy/models" / f"{model}.json").is_file()


@pytest.mark.parametrize(
    "wrong", [{"gpus": 0}, {"gpus": 3}, {"gpus": 16}, {"gpus": "2"}, {"gpus": True}, {"gpsu": 2}, {"serve": None}]
)
def test_a_model_file_with_a_mistake_makes_no_app(wrong, tmp_path, monkeypatch):
    about = {**json.loads((HERE / "models" / f"{MODELS[0]}.json").read_text()), **wrong}
    (tmp_path / "models").mkdir()
    (tmp_path / "models/m.json").write_text(json.dumps(about))
    (tmp_path / "app.json").write_bytes((HERE / "app.json").read_bytes())
    monkeypatch.setattr(release, "HERE", tmp_path)
    with pytest.raises(SystemExit, match=r"m\.json"):
        release.app("m", places=1, warm=1, most=1)


def test_it_says_how_many_gpus_it_rents(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 0))
    assert release.main(["--model", "deepseek-v4.1-flash-1214", "--most", "2"]) == 0
    assert "rents 4 B300 for each copy" in capsys.readouterr().out


def test_a_hosted_model_needs_no_gpu_no_engine_and_no_weights(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 0))
    assert release.main(["--service", "openrouter", "--usd-per-day", "3", "--usd-per-session", "0.5"]) == 0
    said = capsys.readouterr().out
    assert "without a GPU" in said
    assert "credit limit that never resets" in said
    assert "python3 server/deploy/check_key.py --usd-per-day 3\n" in said
    project = tmp_path / "project"
    app = json.loads((project / "app.json").read_text())
    assert app["gpu"] == {"type": "", "count": 0}
    # The check lets it pass, but no worker that cannot keep to it ever starts, and people wait in vain.
    assert "resources" not in app
    assert (app["network"], app["observe"], app["process"]) == ("internet", {"capture": "off"}, {"strict": True})
    assert "artifacts" not in app
    assert app["scaling"] == {"min_warm": 0, "max_replicas": 1, "idle_after_s": 900}
    assert app["recycle"] == "reuse"
    assert not (project / "artifact-source.json").exists()
    env = dict(line.split("=", 1) for line in app["env"])
    assert len(env) == len(app["env"])
    assert float(env["MAXIMUS_READY_SECONDS"]) < app["health"]["startup_timeout_s"]
    assert (env["MAXIMUS_MODEL_USD_PER_DAY"], env["MAXIMUS_MODEL_USD_PER_SESSION"]) == ("3", "0.5")
    assert env["MAXIMUS_MODEL_KEY_FILE"].endswith("/model-key")
    assert "MAXIMUS_MODEL_KEY" not in env
    recipe = (project / "Dockerfile").read_text()
    assert recipe.endswith("FROM light\n")
    assert "ENGINE" not in recipe
    assert "FROM vllm" not in recipe
    # What it says is what the server takes.
    key = tmp_path / "model-key"
    key.write_text("k")
    given = {**env, "MAXIMUS_MODEL_KEY_FILE": str(key), "MAXIMUS_MODELS": str(project / "deploy/models")}
    assert Hosting.from_env(given).service.hosted.usd_per_day == 3


def test_a_key_without_a_limit_has_to_be_wanted(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 0))
    app, key = tmp_path / "project/app.json", tmp_path / "model-key"
    key.write_text("k")

    def needs_limit():
        env = dict(line.split("=", 1) for line in json.loads(app.read_text())["env"])
        given = {"MAXIMUS_MODEL_KEY_FILE": str(key), "MAXIMUS_MODELS": str(tmp_path / "project/deploy/models")}
        return Hosting.from_env({**env, **given}).service.hosted.key_needs_limit

    assert release.main(["--service", "openrouter"]) == 0
    assert needs_limit()
    capsys.readouterr()
    assert release.main(["--service", "openrouter", "--key-without-limit"]) == 0
    assert not needs_limit()
    assert "because you said so" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        release.main(["--key-without-limit"])


def test_the_first_deployment_with_a_key_says_what_is_left_to_do(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    made_up = tmp_path / "sema-app"
    made_up.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/calls\n[ "$1" = validate ]\n')
    made_up.chmod(0o755)
    monkeypatch.setenv("SEMA_APP", str(made_up))
    assert release.main(["--service", "openrouter", "--deploy-and-pay"]) == 1
    assert (tmp_path / "calls").read_text().splitlines()[1:] == ["deploy --timeout 15m"]
    said = capsys.readouterr().out
    assert "--secret-versions" in said
    assert "credit limit that never resets" in said
    made_up.write_text("#!/bin/sh\n")  # and a later one, which works
    assert release.main(["--service", "openrouter", "--deploy-and-pay"]) == 0
    assert "credit limit that never resets" in capsys.readouterr().out


@pytest.mark.parametrize(
    "wrong", [["--usd-per-day", "0"], ["--usd-per-session", "9"], ["--usd-per-day", "nan"], ["--most", "2"]]
)
def test_limits_that_make_no_sense_are_refused(wrong):
    with pytest.raises(SystemExit) as stopped:
        release.main(["--service", "openrouter", *wrong])
    assert stopped.value.code == 2


def test_only_what_the_image_needs_is_put_together(tmp_path):
    (tmp_path / ".sema").mkdir()
    (tmp_path / "old").write_text("x")
    whole, source = release.app(MODELS[0], places=1, warm=0, most=1)
    release.assemble(whole, source, MODELS[0], tmp_path)
    names = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()}
    assert not [n for n in names if ".venv" in n or "test" in n.split("/")[-1] or ".env" in n or n.endswith(".pem")]
    assert (tmp_path / ".sema").is_dir()
    assert not (tmp_path / "old").exists()


def test_everything_that_the_image_copies_is_there():
    parts = re.findall(r"^COPY (?!--from)(\S+)", (HERE / "Dockerfile").read_text(), re.MULTILINE)
    given = (*release.PARTS, "deploy/models")
    assert parts
    for part in parts:
        assert any(part.startswith(known) for known in given), part


def test_every_image_is_pinned():
    text = (HERE / "Dockerfile").read_text() + (HERE / "compose.yaml").read_text()
    images = re.findall(r"^(?:FROM |ARG ENGINE=|\s+image: )(\S+[:/]\S+)", text, re.MULTILINE)
    assert len(images) == 3
    assert all("@sha256:" in image for image in images)


def test_the_first_deployment_has_a_copy_to_wait_for(tmp_path, monkeypatch):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 0))
    release.main([])
    assert json.loads((tmp_path / "project/app.json").read_text())["scaling"] == {"min_warm": 1, "max_replicas": 1}


def tool(tmp_path, code):
    """A made-up sema-app that writes down how it was called."""
    file = tmp_path / "sema-app"
    file.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/calls\nexit {code}\n')
    file.chmod(0o755)
    return str(file)


def test_nothing_is_deployed_without_a_clear_yes(tmp_path, monkeypatch):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 0))
    assert release.main([]) == 0
    calls = tmp_path / "calls"
    assert calls.read_text() == "validate --spec app.json\n"
    assert release.main(["--deploy-and-pay"]) == 0
    assert calls.read_text().splitlines()[2:] == ["deploy --remote-build --timeout 90m"]
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 1))
    calls.unlink()
    assert release.main(["--deploy-and-pay"]) == 1
    assert "deploy" not in calls.read_text()
    monkeypatch.setenv("SEMA_APP", "no-such-tool")
    for wrong in ([], ["--model", "../x"], ["--model", "unknown"], ["--places", "0"]):
        with pytest.raises(SystemExit):
            release.main(wrong)


def test_a_fetched_model_is_checked(tmp_path, monkeypatch):
    data = b"weights"
    hub = tmp_path / "hub/o/r/resolve/v"
    hub.mkdir(parents=True)
    (hub / "a.bin").write_bytes(data)
    monkeypatch.setattr(fetch, "HUB", (tmp_path / "hub").as_uri())
    monkeypatch.setattr(fetch, "__file__", str(tmp_path / "fetch.py"))

    right = hashlib.sha256(data).hexdigest()

    def model(path="a.bin", sha256=right):
        files = [{"path": path, "size": 7, "sha256": sha256}]
        (tmp_path / "m.json").write_text(json.dumps({"repository": "o/r", "revision": "v", "files": files}))
        return fetch.main(["m", str(tmp_path / "out")])

    assert model() == 0
    assert (tmp_path / "out/a.bin").read_bytes() == data
    (hub / "a.bin").unlink()
    assert model() == 0  # it is there already
    (hub / "a.bin").write_bytes(b"another")
    with pytest.raises(SystemExit):
        model(sha256="0" * 64)
    with pytest.raises(SystemExit):
        model(path="../../outside")
    assert not (tmp_path / "out/a.bin.part").exists()


def test_a_model_is_pinned(tmp_path, monkeypatch):
    answers = {
        "tree": [
            {"type": "file", "path": "README.md", "size": 1},
            {"type": "directory", "path": "x"},
            {"type": "file", "path": "config.json", "size": 2},
            {"type": "file", "path": ".eval_results/x.yaml", "size": 2},
            {"type": "file", "path": "inference/model.py", "size": 2},
            {"type": "file", "path": "w.safetensors", "size": 9, "lfs": {"oid": "a" * 64}},
        ]
    }
    monkeypatch.setattr(pin, "_get", lambda url: json.dumps(answers["tree"]).encode() if "/tree/" in url else b"{}")
    monkeypatch.setattr(pin, "__file__", str(tmp_path / "pin.py"))
    assert pin.main(["m", "o/r", "b" * 40, "--", "--flag", "1"]) == 0
    made = json.loads((tmp_path / "m.json").read_text())
    assert made["serve"] == ["--flag", "1"]
    assert [f["path"] for f in made["files"]] == ["config.json", "w.safetensors"]
    assert made["engine"] == pin.ENGINE == re.search("^ARG ENGINE=(.*)$", (HERE / "Dockerfile").read_text(), re.M)[1]
    assert made["files"][0]["sha256"] == hashlib.sha256(b"{}").hexdigest()
    assert (made["gpu"], made["gpus"]) == ("H100", 1)
    (tmp_path / "m.json").write_text(json.dumps({**made, "live": {"kept": True}}))
    assert pin.main(["m", "o/r", "b" * 40, "--gpu", "B300", "--gpus", "4", "--", "--flag", "1"]) == 0
    again = json.loads((tmp_path / "m.json").read_text())
    assert (again["gpu"], again["gpus"], again["live"]) == ("B300", 4, {"kept": True})
    with pytest.raises(SystemExit):
        pin.main(["m", "o/r", "b" * 40, "--gpus", "3"])
    with pytest.raises(SystemExit):
        pin.main(["m", "o/r", "main"])


def test_the_scripts_need_nothing_installed():
    for script in ("release.py", "check_key.py", "models/pin.py", "models/fetch.py"):
        done = subprocess.run([sys.executable, "-I", str(HERE / script), "--help"], capture_output=True, check=False)
        assert done.returncode == 0


def test_the_recipe_of_the_image_is_whole():
    """A slip such as a line that goes on by mistake would otherwise show only in a long build."""
    lines = [line for line in (HERE / "Dockerfile").read_text().splitlines() if not line.startswith("#")]
    steps = [step for step in "\n".join(lines).replace("\\\n", " ").splitlines() if step.strip()]
    known = {"ARG", "FROM", "ENV", "COPY", "RUN", "USER", "EXPOSE", "CMD", "VOLUME", "HEALTHCHECK", "WORKDIR"}
    assert {step.split()[0] for step in steps} == known | {"ENTRYPOINT"}
    assert not [step for step in steps if set(step.split()[1:]) & known - {"CMD"} and not step.startswith("COPY")]
    scripts = [step.removeprefix("RUN ") for step in steps if step.startswith("RUN ")]
    assert len(scripts) == 6
    for script in scripts:
        assert subprocess.run(["sh", "-n", "-c", script], check=False).returncode == 0, script


def test_the_app_says_which_commit_it_was_put_together_from(tmp_path, monkeypatch):
    whole, source = release.app(MODELS[0], places=1, warm=0, most=1)
    monkeypatch.setattr(release, "source_revision", lambda: "def305f1c2ab")
    release.assemble(whole, source, MODELS[0], tmp_path)
    assert (tmp_path / "src/maximus_server/REVISION").read_text() == "def305f1c2ab\n"
    monkeypatch.setattr(release, "source_revision", lambda: None)
    release.assemble(whole, source, MODELS[0], tmp_path)
    assert not (tmp_path / "src/maximus_server/REVISION").exists(), "rather nothing than a guess"


def test_the_commit_of_the_source_is_the_one_that_git_names():
    found = release.source_revision()
    head = subprocess.run(["git", "-C", str(release.SERVER), "rev-parse", "HEAD"], capture_output=True, text=True)
    if head.returncode != 0:
        assert found is None
        return
    commit, _, changed = found.partition("+")
    assert head.stdout.startswith(commit)
    assert len(commit) == 12
    assert changed in ("", "changes")


def test_both_images_take_the_revision_of_their_build():
    for recipe in (release.SERVER / "Dockerfile", release.HERE / "Dockerfile"):
        text = recipe.read_text()
        assert "ARG MAXIMUS_REVISION" in text, recipe
        assert "MAXIMUS_REVISION=${MAXIMUS_REVISION}" in text, recipe
