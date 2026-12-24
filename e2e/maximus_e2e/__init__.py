"""The real core and the real server, run together with a simulated Mac in between.

Everything here is made up: the desktop, the names and the words. No real screen, microphone or input is used.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# `bench` is not part of the installed server, so both are found in the repository.
for _folder in (ROOT / "server", ROOT / "server" / "src"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))
