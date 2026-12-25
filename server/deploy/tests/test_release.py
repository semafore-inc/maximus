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

MODELS = sorted(p.stem for p in (HERE / "models").glob("*.json"))


@pytest.mark.parametrize("model", MODELS)
def test_every_model_makes_an_app(model, tmp_path):
    whole, source = release.app(model, places=6, warm=0, most=1, spare=0)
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
        release.app("m", places=1, warm=1, most=1, spare=0)


def test_it_says_how_many_gpus_it_rents(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 0))
    assert release.main(["--model", "deepseek-v4.1-flash-1214", "--most", "2"]) == 0
    assert "rents 4 B300 for each copy" in capsys.readouterr().out


def test_only_what_the_image_needs_is_put_together(tmp_path):
    (tmp_path / ".sema").mkdir()
    (tmp_path / "old").write_text("x")
    whole, source = release.app(MODELS[0], places=1, warm=0, most=1, spare=0)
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


def test_one_person_pays_for_no_copy_that_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(release.assemble, "__defaults__", (tmp_path / "project",))
    monkeypatch.setenv("SEMA_APP", tool(tmp_path, 0))

    def made(*words):
        assert release.main([*words]) == 0
        app = json.loads((tmp_path / "project/app.json").read_text())
        return app["scaling"], dict(line.split("=", 1) for line in app["env"])["MAXIMUS_COPIES"]

    assert made() == ({"min_warm": 0, "max_replicas": 1}, "1")
    assert made("--warm", "1") == ({"min_warm": 1, "max_replicas": 1}, "1")
    several = {"min_warm": 1, "max_replicas": 2, "headroom_percent": 50}
    assert made("--warm", "1", "--most", "2", "--spare", "50") == (several, "2")


@pytest.mark.parametrize("wrong", [["--spare", "50"], ["--spare", "101", "--most", "2"], ["--spare", "-1"]])
def test_spare_places_need_another_copy(wrong):
    with pytest.raises(SystemExit) as stopped:  # one copy can never have places in reserve elsewhere
        release.main(wrong)
    assert stopped.value.code == 2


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
    for script in ("release.py", "models/pin.py", "models/fetch.py"):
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
    assert len(scripts) == 5
    for script in scripts:
        assert subprocess.run(["sh", "-n", "-c", script], check=False).returncode == 0, script
