"""Runs a program for as long as its own input is open, and so for as long as the server lives.

A server can end without a chance to clean up. Its end of the pipe closes even then. The server starts this
file by itself, without the rest of the package, and in a session of its own, because all of that is ended:

    python -I leash.py /path/to/program
"""

import os
import signal
import subprocess
import sys
import threading

#: How long the program may take to end when it is asked to.
PATIENCE_S = 5.0


def run(program: str) -> None:
    """Waits for the program, and then ends everything that it has started, and itself."""
    signal.signal(signal.SIGTERM, lambda *_: None)  # what it sends to all is not for itself
    child = subprocess.Popen([program], stdin=subprocess.DEVNULL)  # noqa: S603  # the operator named it

    def end_with_the_server() -> None:
        while os.read(0, 4096):
            pass
        os.killpg(0, signal.SIGTERM)
        try:
            child.wait(PATIENCE_S)
        finally:
            os.killpg(0, signal.SIGKILL)

    threading.Thread(target=end_with_the_server, daemon=True).start()
    child.wait()
    os.killpg(0, signal.SIGKILL)


if __name__ == "__main__":
    run(sys.argv[1])
