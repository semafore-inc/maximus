"""``python -m maximus_e2e.show FILE``: a saved trace, one short line for each thing that happened."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_DULL = {"wake", "bar", "epoch"}


def _short(line: dict[str, Any]) -> str | None:
    kind = line["kind"]
    if kind == "sent":
        payload = {k: v for k, v in line["payload"].items() if k not in ("v", "words")}
        return f"  -> {line['track']} {json.dumps(payload)}" + ("" if line["left"] else "  (did not leave)")
    if kind == "effect":
        if line["effect"] in _DULL or line["effect"] == "send":
            return None
        rest = {k: v for k, v in line.items() if k not in ("n", "at", "kind", "cause", "effect", "digest")}
        return f"     core: {line['effect']} {json.dumps(rest)[:200]}"
    if kind == "event":
        if line["event"] == "tick" or (line["event"] == "speech" and line["state"] == "partial"):
            return None
        rest = line.get("message") or {k: v for k, v in line.items() if k not in ("n", "at", "kind", "cause")}
        return f"{line['event']}: {json.dumps(rest)[:260]}"
    rest = {k: v for k, v in line.items() if k not in ("n", "at", "kind", "cause", "now")}
    return f"** {kind} {json.dumps(rest)[:200]}"


def main() -> None:
    """Prints the file."""
    for raw in Path(sys.argv[1]).read_text().splitlines():
        line = json.loads(raw)
        if (short := _short(line)) is not None:
            print(f"{line['n']:5} {line['at']:8.0f}  {short}")


if __name__ == "__main__":
    main()
