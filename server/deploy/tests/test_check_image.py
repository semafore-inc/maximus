"""The check of the image before it is published. Docker is a stand-in here: it has an answer for each question."""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).parents[1]
REPOSITORY = DEPLOY.parents[1]
DOCKER = r"""#!/bin/sh
case "$*" in
*"echo it works"*) kind=works ;;
*Architecture*) kind=platform ;;
*Config.User*) kind=user ;;
*Size*) kind=size ;;
*Config.Env*) kind=settings ;;
history*) kind=history ;;
*safetensors*) kind=names ;;
*"PRIVATE KEY"*) kind=keys ;;
*/Users/*) kind=folders ;;
*sha256sum*) kind=sums ;;
*maximus_hosting*) kind=start ;;
esac
cat "$ANSWERS/$kind"
exit "$(cat "$ANSWERS/$kind.code" 2>/dev/null || echo 0)"
"""


def sums():
    places = {
        "server/src/maximus_server/": "./src/maximus_server/",
        "server/deploy/src/maximus_hosting/": "./src/maximus_hosting/",
    }
    listed = subprocess.run(["git", "ls-files", *places], cwd=REPOSITORY, capture_output=True, text=True, check=True)
    for path in listed.stdout.split():
        blob = subprocess.run(["git", "show", f"HEAD:{path}"], cwd=REPOSITORY, capture_output=True, check=False)
        if blob.returncode == 0:
            [(ours, theirs)] = [(a, b) for a, b in places.items() if path.startswith(a)]
            yield f"{hashlib.sha256(blob.stdout).hexdigest()}  {path.replace(ours, theirs)}"


@pytest.fixture(scope="module")
def good():
    return {
        "works": "it works", "platform": "linux/amd64", "user": "65532:65532", "size": "211000000",
        "settings": "PATH=/usr/bin\nGPG_KEY=ABC", "history": "RUN pip install", "names": "", "keys": "", "folders": "",
        "sums": "\n".join(sums()), "start": "maximus-hosting: set MAXIMUS_ENTRY to one of: ...", "start.code": "2",
    }  # fmt: skip


@pytest.fixture
def check(tmp_path, good):
    if shutil.which("sha256sum") is None:
        pytest.skip("there is no sha256sum here")

    def go(**answers):
        (tmp_path / "docker").write_text(DOCKER)
        (tmp_path / "docker").chmod(0o755)
        for name, text in {**good, **{k.replace("_code", ".code"): v for k, v in answers.items()}}.items():
            (tmp_path / name).write_text(text)
        env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "ANSWERS": str(tmp_path)}
        done = subprocess.run(
            [str(DEPLOY / "check-image.sh"), "x"], env=env, capture_output=True, text=True, check=False
        )
        return done.returncode, done.stdout + done.stderr

    return go


def test_a_good_image_passes(check):
    code, said = check()
    assert (code, said.count("ok  ")) == (0, 5), said


@pytest.mark.parametrize(
    "step", ["works", "platform", "size", "settings", "history", "names", "keys", "folders", "sums"]
)
def test_a_question_that_docker_cannot_answer_is_no_good_answer(check, step):
    code, said = check(**{step: "", f"{step}_code": "125"})
    assert code == 1, said
    assert "WRONG" in said


@pytest.mark.parametrize(
    ("step", "answer", "why"),
    [
        ("platform", "linux/arm64", "amd64"),
        ("user", "", "ordinary user"),
        ("size", "900000000", "too big"),
        ("settings", "MAXIMUS_MODEL_KEY=x", "settings"),
        ("history", "RUN echo sk-or-v1-abc", "holds a key"),
        ("names", "/opt/maximus/.env", "do not belong"),
        ("keys", "/opt/maximus/src/x.py", "hold a key"),
        ("folders", "/opt/maximus/src/x.py", "folder of a person"),
        ("sums", "", "WRONG"),
        ("sums", "0000  ./src/maximus_server/app.py", "not the one of the commit"),
        ("sums", "0000  ./src/maximus_server/mine.py", "not the one of the commit"),
        ("sums", "0000  ./notes.txt", "where this file comes from"),
        ("start", "Traceback", "refuse to start"),
        ("start_code", "0", "refuse to start"),
    ],
)
def test_each_thing_that_does_not_belong_is_found(check, step, answer, why):
    code, said = check(**{step: answer})
    assert code == 1
    assert why in said
