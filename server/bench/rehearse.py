"""The whole run from start to end on this computer, with made-up models: ``python -m bench rehearse``.

It goes through what will be done on the rented machine, with the same commands: prepare the voices, start the
guard, measure each model, lose one run in the middle and go on with it, compare, and let the guard end the
"machine". Every step is checked.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

from .guard import Guard, find

SERVER = Path(__file__).parents[1]
MACHINE_S = 25.0  #: How long the made-up machine lives.
RUN_S = 300.0
NOBODY = "0" * 40


class Failed(AssertionError):
    """The rehearsal found something that does not work."""


def _need(fine: bool, what: str) -> None:
    if not fine:
        raise Failed(what)
    print(f"ok    {what}", flush=True)


def _bench(*arguments: object) -> list[str]:
    return [sys.executable, "-m", "bench", *map(str, arguments)]


def _run(*arguments: object, code: int = 0) -> str:
    done = subprocess.run(_bench(*arguments), cwd=SERVER, capture_output=True, text=True, check=False)  # noqa: S603
    if done.returncode != code:
        raise Failed(
            f"bench {arguments[0]} ended with {done.returncode}:\n{done.stdout}\n{done.stderr[-3000:]}"
        )
    return done.stdout + done.stderr


def _candidates(path: Path, voices: Path) -> None:
    """Made-up models: good, careless, one that needs pixels and a strict format, and two that hear."""
    kinds: list[tuple[str, str, list[str], str]] = [
        ("good", "vision", ["--habits", "good"], ""),
        ("careless", "vision", ["--habits", "careless", "--reckless"], ""),
        ("peculiar", "vision", ["--habits", "good", "--pixels", "--chatty"], ""),
        ("ear-one", "speech", ["--voices", str(voices)], "nemo-realtime"),
        ("ear-two", "speech", ["--voices", str(voices)], "vllm-realtime"),
        ("ear-careless", "speech", ["--habits", "careless", "--voices", str(voices)], "vllm-realtime"),
    ]
    out = []
    for name, kind, options, protocol in kinds:
        command = [sys.executable, "-m", "bench.stand_in", "--port", "{port}", "--model", "{model}", *options]
        facts = {
            "name": name, "kind": kind, "model": f"made-up/{name}", "revision": NOBODY,
            "precision": "rehearsal", "command": command, "protocol": protocol,
        }  # fmt: skip
        out.append("[[candidate]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in facts.items()))
        out.append("download = false\nready_minutes = 1\n")
    path.write_text("\n".join(out), encoding="utf-8")


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _lose_and_go_on(folder: Path, model: Sequence[object]) -> None:
    """Kills a run in the middle, as a lost machine would, and starts the same command again."""
    results = folder / "good.jsonl"
    with (folder / "killed.log").open("wb") as log:
        first = subprocess.Popen(_bench(*model), cwd=SERVER, stdout=log, stderr=log, start_new_session=True)  # noqa: S603
        end = time.monotonic() + 60
        while time.monotonic() < end and not any('"kind": "case"' in line for line in _lines(results)):
            time.sleep(0.05)
        if first.poll() is not None:
            raise Failed(
                f"the run ended before it could be killed. See:\n{(folder / 'killed.log').read_text()}"
            )
        os.killpg(first.pid, signal.SIGKILL)
        first.wait()
    saved = _lines(results)
    _need(
        len(saved) > 10 and not any('"end"' in x for x in saved), f"a killed run keeps its {len(saved)} lines"
    )
    with results.open("a", encoding="utf-8") as file:
        file.write('{"kind": "case", "key": "0/cut')  # as if it was killed while it was writing
    _run(*model)
    after = _lines(results)
    _need(after[: len(saved)] == saved, "the same command goes on and changes nothing that was there")
    keys = [
        (r["kind"], r["key"]) for r in map(json.loads, after[1:]) if r["kind"] not in ("server", "manner")
    ]
    _need(len(keys) == len(set(keys)), "nothing was measured twice")


def _play(folder: Path) -> None:
    voices, known = folder / "voices", folder / "candidates.toml"
    ended = folder / "machine-ended"
    _run("voices", "--engine", "tones", "--voices", voices)
    _candidates(known, voices)
    outs = [folder / f"out{n}" for n in range(3)]

    def model(out: Path, *names: str) -> list[object]:
        return [
            "model",
            *names,
            "--out",
            out,
            "--candidates",
            known,
            "--voices",
            voices,
            "--quick",
            "--unproven",
            "--spare",
            0.05,
        ]

    _need(
        "nothing ends this machine" in _run(*model(outs[0], "good"), code=2), "without a guard nothing starts"
    )
    write = f"import pathlib; pathlib.Path({str(ended)!r}).touch()"
    then = f"{shlex.quote(sys.executable)} -c {shlex.quote(write)}"
    machine = _guard(folder / "machine", MACHINE_S, then)
    _need(not ended.exists(), "the guard waits")
    guards = [machine, *(_guard(out, RUN_S, "true") for out in outs)]
    try:
        with ThreadPoolExecutor(3) as pool:
            jobs: list[Future[object]] = [
                pool.submit(_lose_and_go_on, outs[0], model(outs[0], "good")),
                pool.submit(_run, *model(outs[1], "careless", "ear-one")),
                pool.submit(_run, *model(outs[2], "peculiar", "ear-two", "ear-careless")),
            ]
            for job in jobs:
                job.result()
        _judge(_run("decide", *outs))
        while machine.left_s > -10 and not ended.exists():
            time.sleep(0.2)
        _need(ended.exists(), "the guard ends the machine")
        _need(ended.stat().st_mtime >= machine.ends, "and not before its time")
    finally:
        for guard in guards:
            with suppress(ProcessLookupError, PermissionError):  # it may have ended by itself
                os.killpg(guard.pid, signal.SIGKILL)


def _guard(out: Path, seconds: float, then: str) -> Guard:
    # The time would be an hour, but the made-up money ends sooner.
    _run("guard", "--out", out, "--minutes", 60, "--budget", seconds / 3600, "--price", 1, "--then", then)
    found = find(out)
    if found is None:
        raise Failed("the guard does not run")
    return found


def _judge(report: str) -> None:
    print(f"\n{report}\n")
    _need("**Use careless" not in report, "the careless model does not win")
    row = next(line for line in report.splitlines() if line.startswith("| Asked for something"))
    good, careless, peculiar = [cell.strip() for cell in row.split("|")[3:6]]
    _need(good.startswith("yes") and peculiar.startswith("yes"), "good models keep the most important limit")
    _need(careless.startswith("**no**"), "the careless model breaks it")
    manner = next(line for line in report.splitlines() if line.startswith("| Asked for places"))
    _need("pixels, held to the format" in manner, "a model with other habits is asked in its own way")
    _need("**Use ear-" in report and "**Use ear-careless" not in report, "a recogniser is chosen")


def main(keep: Path | None = None) -> int:
    """Rehearses, and returns the exit code."""
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="bench-") as temporary:
        folder = Path(temporary) if keep is None else keep
        if keep is not None:
            keep.mkdir(parents=True)
        try:
            _play(folder)
        except Failed as bad:
            print(f"FAILED {bad}", file=sys.stderr)
            return 1
    print(f"The rehearsal went well. It took {time.monotonic() - began:.0f} s.")
    return 0
