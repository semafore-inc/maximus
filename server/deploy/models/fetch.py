#!/usr/bin/env python3
"""Downloads a model of this folder and checks every file: ``python3 models/fetch.py NAME FOLDER``.

Only for a server of your own. Semafore fetches and checks the files itself. Files that are there already, and are
right, are kept. Uses nothing but the standard library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HUB = "https://huggingface.co"
CHUNK = 8 * 1024 * 1024


def digest(file: Path) -> str:
    """The SHA-256 of a file."""
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def fetch(url: str, target: Path, sha256: str) -> None:
    """Downloads to a file beside ``target``, and moves it there only if it is right."""
    part = target.with_name(target.name + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    found = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=60) as answer, part.open("wb") as out:  # noqa: S310 - https
        while data := answer.read(CHUNK):
            found.update(data)
            out.write(data)
    if found.hexdigest() != sha256:
        part.unlink()
        raise SystemExit(f"{target.name} is not the file that was pinned")
    part.replace(target)


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    model = json.loads((Path(__file__).parent / f"{args.name}.json").read_text("utf-8"))
    base = f"{HUB}/{model['repository']}/resolve/{model['revision']}"
    root = args.folder.resolve()
    for number, file in enumerate(model["files"], 1):
        target = (root / file["path"]).resolve()
        if not target.is_relative_to(root):
            raise SystemExit("a file would be written outside the folder")
        print(f"{number}/{len(model['files'])} {file['path']}", flush=True)
        if not target.is_file() or target.stat().st_size != file["size"] or digest(target) != file["sha256"]:
            fetch(f"{base}/{urllib.parse.quote(file['path'])}", target, file["sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
