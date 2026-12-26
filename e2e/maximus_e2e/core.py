"""The real Rust core, loaded through its C interface (``core/include/maximus_core.h``)."""

from __future__ import annotations

import ctypes
import json
import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import ROOT

_NAME = "libmaximus_core.dylib" if sys.platform == "darwin" else "libmaximus_core.so"
LIBRARY = ROOT / "e2e" / ".build" / "core" / "release" / _NAME


@lru_cache(maxsize=1)
def _library() -> ctypes.CDLL:
    path = Path(os.environ.get("MAXIMUS_CORE_LIBRARY", LIBRARY))
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing. Run e2e/build-core.sh first")
    lib = ctypes.CDLL(str(path))
    lib.maximus_core_new.argtypes = [ctypes.c_char_p]
    lib.maximus_core_new.restype = ctypes.c_void_p
    lib.maximus_core_handle.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint64]
    # Not c_char_p: ctypes would copy the text and lose the address that has to be freed.
    lib.maximus_core_handle.restype = ctypes.c_void_p
    lib.maximus_string_free.argtypes = [ctypes.c_void_p]
    lib.maximus_string_free.restype = None
    lib.maximus_core_free.argtypes = [ctypes.c_void_p]
    lib.maximus_core_free.restype = None
    return lib


class Core:
    """One core. Use it from one thread, as the header asks."""

    def __init__(self, settings: dict[str, Any] | None = None) -> None:
        self._lib = _library()
        given = None if settings is None else json.dumps(settings).encode()
        self._core: int | None = self._lib.maximus_core_new(given)

    def handle(self, event: dict[str, Any], now_ms: int) -> list[dict[str, Any]]:
        """Gives the core one event and returns the effects to carry out, in order."""
        if self._core is None:
            raise RuntimeError("the core was closed")
        address = self._lib.maximus_core_handle(self._core, json.dumps(event).encode(), now_ms)
        if not address:
            raise RuntimeError("the core returned nothing, which the header says never happens")
        try:
            effects: list[dict[str, Any]] = json.loads(ctypes.string_at(address))
        finally:
            self._lib.maximus_string_free(address)
        return effects

    def close(self) -> None:
        """Frees the core."""
        if self._core is not None:
            self._lib.maximus_core_free(self._core)
            self._core = None
