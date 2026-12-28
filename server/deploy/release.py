#!/usr/bin/env python3
"""Puts the app together for Semafore, checks it, and deploys it if you say so.

    python3 server/deploy/release.py                              puts it together and checks it. Costs nothing
    python3 server/deploy/release.py --deploy-and-pay             also deploys it

    python3 server/deploy/release.py --service openrouter         the same without a GPU: the model is a hosted one

A deployed app rents the GPUs of its model while it runs. With ``--warm 1``, that is all the time. With ``--warm 0``, it
is from the first session until a while after the last. An older platform starts nothing by itself for the first
deployment, and that one then waits in vain without ``--warm 1``. During a later deployment, the old and the new copy
run side by side until the last session of the old one is over. ``sema-app app delete`` ends everything.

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
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent
PROJECT = HERE / ".build" / "maximus"
MODEL = "holo4-35b-fp8"
WEIGHTS = "/semaphore/artifacts/model"
#: With a hosted model. The name of the secret is the name of its file.
SERVICES = ("openrouter",)
SERVED = "inkling-2-small"
KEY = "model-key"
#: No ``resources`` here, whatever the check says about it: see the README.
WITHOUT_GPU: Mapping[str, Any] = {
    "gpu": {"type": "", "count": 0},
    "network": "internet",  # the platform knows no smaller door than this one
    "startup": {"phases": "stdout", "image_timeout_s": 900},
}
#: How long an empty copy stays. A small machine is cheap, and a new one takes more than a minute to come.
STAYS = 900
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


def app(model: str, *, places: int, warm: int, most: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """``app.json`` and ``artifact-source.json`` for a model of ``models/``."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", model) or not (file := HERE / "models" / f"{model}.json").is_file():
        known = ", ".join(sorted(path.stem for path in (HERE / "models").glob("*.json")))
        raise SystemExit(f"there is no model {model!r}. Known: {known}")
    about = described(file)
    base = json.loads((HERE / "app.json").read_text("utf-8"))
    env = [f"MAXIMUS_HOSTED_MODEL={model}", f"MAXIMUS_WEIGHTS={WEIGHTS}", f"MAXIMUS_PLACES={places}"]
    files = [{**one, "sha256": f"sha256:{one['sha256']}"} for one in about["files"]]
    whole = {
        **base,
        "gpu": {"type": about["gpu"], "count": about["gpus"]},
        "sessions_per_replica": places,
        "scaling": {"min_warm": warm, "max_replicas": most},
        "env": [*base["env"], *env],
        "artifacts": {"mount_path": WEIGHTS, "files": files},
    }
    return whole, {"huggingface": {"repository": about["repository"], "revision": about["revision"]}}


def without_gpu(
    whole: dict[str, Any], service: str, day: float, session: float, *, limit: bool = True
) -> dict[str, Any]:
    """The same app with its model at a hosted service. Our own GPU is one option of this program away."""
    env = {
        **dict(line.split("=", 1) for line in whole["env"]),
        "MAXIMUS_READY_SECONDS": "60",
        "MAXIMUS_MODEL_SERVICE": service,
        "MAXIMUS_MODEL_KEY_FILE": f"/run/semaphore/secrets/{KEY}",
        "MAXIMUS_MODEL_USD_PER_DAY": f"{day:g}",
        "MAXIMUS_MODEL_USD_PER_SESSION": f"{session:g}",
        **({} if limit else {"MAXIMUS_MODEL_KEY_LIMIT": "none"}),
    }
    del env["MAXIMUS_WEIGHTS"]
    return {
        **{name: value for name, value in whole.items() if name != "artifacts"},
        **WITHOUT_GPU,
        "scaling": {**whole["scaling"], "idle_after_s": STAYS},
        "health": {**whole["health"], "startup_timeout_s": 90},
        "env": [f"{name}={value}" for name, value in env.items()],
    }


def recipe_for(model: str, *, light: bool) -> str:
    """The Dockerfile. A platform builds what comes last in it."""
    recipe = (HERE / "Dockerfile").read_text("utf-8")
    if light:
        kept, _, _ = recipe.partition("# The last one is what a platform builds.")
        return re.sub("(?ms)^# vLLM\\. .*?^ARG ENGINE=.*?$", "", kept) + "FROM light\n"
    engine = json.loads((HERE / "models" / f"{model}.json").read_text("utf-8"))["engine"]
    return re.sub("(?m)^ARG ENGINE=.*$", f"ARG ENGINE={engine}", recipe)


def source_revision() -> str | None:
    """The commit of this checkout, with ``+changes`` if the source of the server differs from it."""

    def git(*words: str) -> str | None:
        try:
            words = ("git", "-C", str(SERVER), *words)
            done = subprocess.run(words, capture_output=True, text=True, check=False)
        except OSError:
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    commit = git("rev-parse", "--short=12", "HEAD")
    if commit is None:
        return None
    return commit + "+changes" if git("status", "--porcelain", "--", *PARTS) else commit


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
    # The server tells every app which commit it runs: maximus_server/revisions.py reads this file.
    if (revision := source_revision()) is not None:
        (project / "src/maximus_server/REVISION").write_text(revision + "\n", "utf-8")
    (project / "deploy/models").mkdir()
    shutil.copy2(HERE / "models" / f"{model}.json", project / "deploy/models")
    light = whole["gpu"]["count"] == 0
    (project / "Dockerfile").write_text(recipe_for(model, light=light), "utf-8")
    shutil.copy2(HERE / "Dockerfile.dockerignore", project / ".dockerignore")
    # Without spaces, because the platform takes 64 KiB at most.
    (project / "app.json").write_text(json.dumps(whole, separators=(",", ":")) + "\n", "utf-8")
    if not light:
        (project / "artifact-source.json").write_text(json.dumps(source) + "\n", "utf-8")
    return project


#: Printed each time, because nothing else limits the money whatever happens to the copies.
OWN_KEY = """
The limit for a day also holds for a new copy, because it asks the service what the key has spent today. The limit for a
session begins again with each session, and nothing here holds over several days. What always holds is the limit of the
key at the service. So make a key for this app alone, with a credit limit that never resets. Without one, the server
asks the model nothing, and says so in the app. This asks for the key, and says whether it and the account have enough:

    python3 server/deploy/check_key.py --usd-per-day {day:g}
"""

#: The same for somebody who has decided against that limit.
NO_LIMIT = """
The key may be without a credit limit, because you said so. The limit for a day also holds for a new copy, because it
asks the service what the key has spent today, wherever it was used. The limit for a session begins again with each
session. Nothing holds over several days but the credit of the account, and not even that if the account
buys more by itself. This looks at the key and the account:

    python3 server/deploy/check_key.py --usd-per-day {day:g} --key-without-limit
"""

#: ``sema-app deploy`` cannot give an app its first secret. Later deployments keep the one that is in use.
FIRST = f"""
The first deployment has no key yet, so its copy could not start. Once, in {{project}}:

    sema-app org-secret create --name {KEY}          asks for the key, and says a version, sv_...
    sema-app deployment stage --spec app.json --image-proof image-proof.json \\
        --secret-versions sv_... --idempotency-key first-key
    sema-app deployment status --operation ID       until it says candidate_ready
    sema-app deployment promote --operation ID
"""


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    usual = f"{MODEL}, or {SERVED} with --service"
    parser.add_argument("--model", help=f"a file of models/, without .json (default: {usual})")
    parser.add_argument("--service", choices=SERVICES, help="ask the model there, instead of renting GPUs for it")
    parser.add_argument(
        "--usd-per-day", type=float, default=5, help="the most that a copy spends at --service (default: 5)"
    )
    parser.add_argument("--usd-per-session", type=float, default=2, help="the most for one session (default: 2)")
    parser.add_argument(
        "--key-without-limit",
        action="store_true",
        help="ask the model at --service even if the key has no credit limit that never resets",
    )
    parser.add_argument("--places", type=int, default=8, help="sessions on one copy (default: 8)")
    parser.add_argument(
        "--warm", type=int, choices=(0, 1), help="copies that wait for people (default: 1, or 0 with --service)"
    )
    parser.add_argument("--most", type=int, default=1, help="the most copies for sessions (default: 1)")
    parser.add_argument("--deploy-and-pay", action="store_true", help="deploy it. This costs money")
    args = parser.parse_args(argv)
    if not 1 <= args.places <= 256 or not 1 <= args.most <= 64:
        parser.error("--places goes from 1 to 256, and --most from 1 to 64")
    if args.service and args.most > 1:
        parser.error("--service goes with one copy, because each one counts for itself what the model costs")
    if args.key_without_limit and not args.service:
        parser.error("--key-without-limit goes with --service")
    if not 0 < args.usd_per_session <= args.usd_per_day <= 1000:
        parser.error("--usd-per-session is above 0 and at most --usd-per-day, which is at most 1000")
    model = args.model or (SERVED if args.service else MODEL)
    warm = args.warm if args.warm is not None else 0 if args.service else 1
    whole, source = app(model, places=args.places, warm=warm, most=args.most)
    if args.service:
        limit = not args.key_without_limit
        whole = without_gpu(whole, args.service, args.usd_per_day, args.usd_per_session, limit=limit)
    project = assemble(whole, source, model)
    tool = os.environ.get("SEMA_APP", "sema-app")
    if shutil.which(tool) is None:
        raise SystemExit(f"it is put together in {project}, but sema-app is missing, so it could not be checked")
    if subprocess.run([tool, "validate", "--spec", "app.json"], cwd=project, check=False).returncode:
        return 1
    if args.service:
        print((NO_LIMIT if args.key_without_limit else OWN_KEY).format(day=args.usd_per_day))
    if not args.deploy_and_pay:
        rents = f"rents {whole['gpu']['count']} {whole['gpu']['type']} for each copy"
        if args.service:
            rents = "rents a small machine without a GPU. The service is paid for each request"
        print(f"Checked, and nothing was sent. With --deploy-and-pay it is deployed. While it runs, it {rents}.")
        return 0
    if args.service:
        return _deploy_with_key(tool, project)
    # The image is built there, because this one is large and needs another processor than a Mac's.
    command = [tool, "deploy", "--remote-build", "--timeout", "90m"]
    return subprocess.run(command, cwd=project, check=False).returncode


def _deploy_with_key(tool: str, project: Path) -> int:
    """This image is small, so it is built here. That leaves its proof here, which the first step with a key needs."""
    code = subprocess.run([tool, "deploy", "--timeout", "15m"], cwd=project, check=False).returncode
    if code:
        print(FIRST.format(project=project))
    return code


if __name__ == "__main__":
    sys.exit(main())
