"""The real core and the real server, run together with a simulated Mac in between.

Everything here is made up: the desktop, the names and the words. No real screen, microphone or input is used.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _server() -> Path:
    """The server to test: the one that was asked for, else this checkout's, else what take-server.sh took."""
    if asked := os.environ.get("MAXIMUS_SERVER"):
        return Path(asked).resolve()
    own = ROOT / "server"
    return own if (own / "src").exists() else ROOT / "e2e" / ".build" / "server"


SERVER = _server()
if not (SERVER / "src" / "maximus_server").exists():
    raise FileNotFoundError(f"there is no server in {SERVER}. e2e/take-server.sh takes one from a branch")

# `bench` is not part of the installed server, so both are found in its folder.
for _folder in (SERVER, SERVER / "src"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))
