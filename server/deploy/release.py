#!/usr/bin/env python3
"""Puts the app together for Semafore, checks it, and deploys it if you say so.

    python3 server/deploy/release.py                              puts it together and checks it. Costs nothing
    python3 server/deploy/release.py --deploy-and-pay             also deploys it

A deployed app rents the GPUs of its model while it runs. As it is set, that is from the first session until a while
after the last, and one copy at most: right for one person. A deployment starts a copy once, to see whether it works.
With ``--warm 1`` a loaded copy always waits, and is always paid for. Once several people use it, take
``--warm 1 --most 2 --spare 50``: the second copy then starts before the last place is taken.

During a later deployment, the old and the new copy run side by side until the last session of the old one is over.
``sema-app app delete`` ends everything.

It needs ``sema-app``, signed in. Uses nothing but the standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent
PROJECT = HERE / ".build" / "maximus"
MODEL = "holo4-35b-fp8"
WEIGHTS = "/semaphore/artifacts/model"
#: GPUs that one copy can have. All of them are in one machine.
SIZES = (1, 2, 4, 8)
#: What a file of ``models/`` says. ``gpus`` is 1 if it is left out. ``live`` is for the live server alone.
KEYS = frozenset({"about", "repository", "revision", "gpu", "gpus", "engine", "serve", "files", "live"})
#: What the image needs, from the folder above this one.
PARTS = (
    "src/maximus_server",
    "deploy/src/maximus_hosting",
    "deploy/src/maximus_signin",
    "deploy/rehearsal/bin",
    "deploy/rehearsal/models",
    "deploy/requirements.lock",
    "deploy/requirements-cuda12.lock",
    "deploy/requirements-signin.lock",
)


def described(file: Path) -> dict[str, Any]:
    """The file of a model. A typing error in it must not rent something else than was meant."""
    about: dict[str, Any] = json.loads(file.read_text("utf-8"))
    if wrong := (about.keys() - KEYS) | (KEYS - {"gpus", "live"} - about.keys()):
        raise SystemExit(f"{file.name}: unknown or missing: {', '.join(sorted(wrong))}")
    gpus = about.setdefault("gpus", 1)
    if type(gpus) is not int or gpus not in SIZES or not isinstance(about["serve"], list):
        raise SystemExit(f"{file.name}: gpus must be one of {SIZES}, and serve a list")
    return about


def app(model: str, *, places: int, warm: int, most: int, spare: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """``app.json`` and ``artifact-source.json`` for a model of ``models/``."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", model) or not (file := HERE / "models" / f"{model}.json").is_file():
        known = ", ".join(sorted(path.stem for path in (HERE / "models").glob("*.json")))
        raise SystemExit(f"there is no model {model!r}. Known: {known}")
    about = described(file)
    base = json.loads((HERE / "app.json").read_text("utf-8"))
    env = [f"MAXIMUS_HOSTED_MODEL={model}", f"MAXIMUS_WEIGHTS={WEIGHTS}", f"MAXIMUS_PLACES={places}"]
    env += [f"MAXIMUS_COPIES={most}"]
    files = [{**one, "sha256": f"sha256:{one['sha256']}"} for one in about["files"]]
    whole = {
        **base,
        "gpu": {"type": about["gpu"], "count": about["gpus"]},
        "sessions_per_replica": places,
        "scaling": {"min_warm": warm, "max_replicas": most, **({"headroom_percent": spare} if spare else {})},
        "env": [*base["env"], *env],
        "artifacts": {"mount_path": WEIGHTS, "files": files},
    }
    return whole, {"huggingface": {"repository": about["repository"], "revision": about["revision"]}}


def assemble(whole: dict[str, Any], source: dict[str, Any], model: str, project: Path = PROJECT) -> Path:
    """Copies what the image needs into a folder of its own, so that nothing else is ever sent anywhere."""
    state = project / ".sema"  # what sema-app remembers about deployments
    for old in project.iterdir() if project.is_dir() else ():
        if old != state:
            shutil.rmtree(old) if old.is_dir() else old.unlink()
    for part in PARTS:
        target = project / part
        target.parent.mkdir(parents=True, exist_ok=True)
        if (SERVER / part).is_dir():
            shutil.copytree(SERVER / part, target, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(SERVER / part, target)
    (project / "deploy/models").mkdir()
    shutil.copy2(HERE / "models" / f"{model}.json", project / "deploy/models")
    recipe = (HERE / "Dockerfile").read_text("utf-8")
    engine = json.loads((HERE / "models" / f"{model}.json").read_text("utf-8"))["engine"]
    (project / "Dockerfile").write_text(re.sub("(?m)^ARG ENGINE=.*$", f"ARG ENGINE={engine}", recipe), "utf-8")
    shutil.copy2(HERE / "Dockerfile.dockerignore", project / ".dockerignore")
    # Without spaces, because the platform takes 64 KiB at most.
    (project / "app.json").write_text(json.dumps(whole, separators=(",", ":")) + "\n", "utf-8")
    (project / "artifact-source.json").write_text(json.dumps(source) + "\n", "utf-8")
    return project


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default=MODEL, help=f"a file of models/, without .json (default: {MODEL})")
    parser.add_argument("--places", type=int, default=8, help="sessions on one copy (default: 8)")
    parser.add_argument("--warm", type=int, choices=(0, 1), default=0, help="copies that wait for people (default: 0)")
    parser.add_argument("--most", type=int, default=1, help="the most copies for sessions (default: 1)")
    parser.add_argument(
        "--spare",
        type=int,
        default=0,
        help="places to keep free, in percent of those taken; needs --most 2 (default: 0)",
    )
    parser.add_argument("--deploy-and-pay", action="store_true", help="deploy it. This rents GPUs")
    args = parser.parse_args(argv)
    if not 1 <= args.places <= 256 or not 1 <= args.most <= 64:
        parser.error("--places goes from 1 to 256, and --most from 1 to 64")
    if not 0 <= args.spare <= 100 or (args.spare and args.most < 2):
        parser.error("--spare goes from 0 to 100, and needs --most 2 or more")
    whole, source = app(args.model, places=args.places, warm=args.warm, most=args.most, spare=args.spare)
    project = assemble(whole, source, args.model)
    tool = os.environ.get("SEMA_APP", "sema-app")
    if shutil.which(tool) is None:
        raise SystemExit(f"it is put together in {project}, but sema-app is missing, so it could not be checked")
    if subprocess.run([tool, "validate", "--spec", "app.json"], cwd=project, check=False).returncode:
        return 1
    if not args.deploy_and_pay:
        rents = f"rents {whole['gpu']['count']} {whole['gpu']['type']} for each copy"
        print(f"Checked, and nothing was sent. With --deploy-and-pay it is deployed, and {rents} while it runs.")
        return 0
    # The image is built there, because this one is large and needs another processor than a Mac's.
    command = [tool, "deploy", "--remote-build", "--timeout", "90m"]
    return subprocess.run(command, cwd=project, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
