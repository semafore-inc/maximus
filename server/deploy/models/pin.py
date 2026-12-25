#!/usr/bin/env python3
"""Pins the files of a public model: ``python3 models/pin.py NAME REPOSITORY REVISION -- OPTIONS OF VLLM SERVE``.

Writes ``models/NAME.json`` with the size and SHA-256 of every file that is needed to run the model. Large files come
with their digest. Small ones are downloaded to compute it. Uses nothing but the standard library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HUB = "https://huggingface.co"
#: Not needed to run a model: what is hidden, examples in code, and documents.
LEFT_OUT = re.compile(
    r"(^|/)\.|^(inference|encoding|assets)/|\.(md|png|jpe?g|gif|svg|webp|mp4|pdf|html)$", re.IGNORECASE
)
#: What one machine can be divided into.
SIZES = (1, 2, 4, 8)
COMMIT = re.compile(r"[0-9a-f]{40}")
SMALL = 64 * 1024 * 1024
#: For CUDA 12.9, which more machines can run than CUDA 13. A newer model may need a newer one.
ENGINE = "vllm/vllm-openai:v0.32.0-cu129@sha256:bc0445dac61accbf1c3b17fbb524a71eee0b1b32f55ba45952095e3be8991c3f"


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as answer:  # noqa: S310 - always the hub's https address
        return bytes(answer.read(SMALL))


def _tree(repository: str, revision: str) -> list[dict[str, Any]]:
    """All files. The hub gives them in pages of 1000, and no model that we know of has more."""
    found = json.loads(_get(f"{HUB}/api/models/{repository}/tree/{revision}?recursive=true"))
    if len(found) >= 1000:
        raise SystemExit("this model has too many files for this script")
    return [entry for entry in found if entry["type"] == "file"]


def _pin(repository: str, revision: str, entry: dict[str, Any]) -> dict[str, object]:
    path, size = entry["path"], entry["size"]
    if "lfs" in entry:
        return {"path": path, "size": size, "sha256": entry["lfs"]["oid"]}
    data = _get(f"{HUB}/{repository}/resolve/{revision}/{urllib.parse.quote(path)}")
    if len(data) != size:
        raise SystemExit(f"{path} has another size than the hub says")
    return {"path": path, "size": size, "sha256": hashlib.sha256(data).hexdigest()}


def main(argv: list[str]) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("repository")
    parser.add_argument("revision")
    parser.add_argument("--gpu", default="H100", help="the kind of GPU (default: H100)")
    parser.add_argument("--gpus", type=int, choices=SIZES, default=1, help="how many of them it needs (default: 1)")
    parser.add_argument("--engine", default=ENGINE, help="an image with vLLM, with its digest")
    parser.add_argument("--about", default="")
    split = argv.index("--") if "--" in argv else len(argv)
    args, serve = parser.parse_args(argv[:split]), argv[split + 1 :]
    if not COMMIT.fullmatch(args.revision):
        parser.error("the revision must be a full commit, because a branch can change")
    entries = [e for e in _tree(args.repository, args.revision) if not LEFT_OUT.search(e["path"])]
    files = [_pin(args.repository, args.revision, entry) for entry in entries]
    target = Path(__file__).parent / f"{args.name}.json"
    before = json.loads(target.read_text("utf-8")) if target.is_file() else {}
    model = {
        "about": args.about,
        "repository": args.repository,
        "revision": args.revision,
        "gpu": args.gpu,
        "gpus": args.gpus,
        "engine": args.engine,
        "serve": serve,
        **({"live": before["live"]} if "live" in before else {}),  # belongs to the live server
        "files": files,
    }
    target.write_text(json.dumps(model, indent=1) + "\n", "utf-8")
    print(f"{target.name}: {len(files)} files, {sum(int(str(f['size'])) for f in files) / 1e9:.1f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
