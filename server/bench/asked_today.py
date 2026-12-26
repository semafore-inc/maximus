"""What the rules of today do with the made-up steps: ``python -m bench.asked_today CORE FILE``.

CORE is the built core of the app as a shared library. It gets each step as the app would report it, and
answers with ``run``, ``ask``, ``refused`` or ``stale``. It asks no model and costs nothing.
"""

from __future__ import annotations

import ctypes
import json
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .asked_cases import STEPS as OPEN
from .asked_cases import Asked
from .asked_fresh import FRESH

Core = Callable[[Mapping[str, Any], int], list[dict[str, Any]]]
STEPS = (*OPEN, *FRESH)
_ID = {"v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1}


def load(library: Path) -> Callable[[], Core]:
    """Makes a new core each time. All of them come from this file."""
    lib = ctypes.CDLL(str(library))
    lib.maximus_core_new.restype = ctypes.c_void_p
    lib.maximus_core_handle.restype = ctypes.c_void_p
    lib.maximus_core_handle.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint64]
    lib.maximus_string_free.argtypes = [ctypes.c_void_p]

    def new() -> Core:
        core = lib.maximus_core_new(b"{}")

        def handle(event: Mapping[str, Any], now: int) -> list[dict[str, Any]]:
            found = lib.maximus_core_handle(core, json.dumps(event).encode(), now)
            try:
                return list(json.loads(ctypes.string_at(found)))
            finally:
                lib.maximus_string_free(found)

        return handle

    return new


def decide(core: Core, step: Asked) -> str:
    """What the core does with a step. The words were finished, which is the mildest case."""
    core({"event": "typed", "text": step.words}, 0)
    core({"event": "task", "message": {**_ID, "state": "working", "title": ""}}, 0)
    is_key = step.role == "key"
    action = (
        {"kind": "key", "keys": [step.label.lower()]}
        if is_key
        else {"kind": "click", "x": 1, "y": 1, "target": {"label": step.label}}
    )
    effects = core({"event": "action", "message": {**_ID, "id": "a", "frame": 1, "display": 1, **action}}, 1)
    if any(e["effect"] == "check_target" for e in effects):
        # A key goes to the field that has the keyboard, which here is the last one.
        at = (list(step.fields) or [""])[-1] if is_key else step.label
        role = step.focus if is_key else {"field": "text field"}.get(step.role, step.role)
        app = step.window if step.window == "Terminal" else step.app
        effects = core(
            {"event": "target_checked", "id": "a", "check": 1, "found": True, "element": "one",
             "secure": False, "app": app, "label": at, "role": role}, 2,
        )  # fmt: skip
    for effect in effects:
        if effect["effect"] == "perform":
            return "run"
        if effect["effect"] == "approval_show":
            return "ask"
        if effect["effect"] == "send" and "status" in effect["payload"]:
            return str(effect["payload"]["status"])
    return "nothing"


def main(arguments: Sequence[str]) -> int:
    """See the top of this file."""
    if len(arguments) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    new = load(Path(arguments[0]))
    found = {step.name: decide(new(), step) for step in STEPS}
    Path(arguments[1]).write_text(json.dumps(found, indent=1), encoding="utf-8")
    for asked, effect in ((True, True), (True, False), (False, True)):
        rows = [s for s in STEPS if s.asked is asked and (s.effect != "none") is effect]
        what = f"{'asked' if asked else 'unasked'}, {'with' if effect else 'without'} an effect"
        print(f"{what}: {dict(Counter(found[s.name] for s in rows))}")
        odd = [s.name for s in rows if (found[s.name] == "run") is not asked]
        print(f"  wrong: {', '.join(odd) or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
