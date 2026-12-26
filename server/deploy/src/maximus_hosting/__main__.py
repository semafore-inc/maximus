"""``python3 -m maximus_hosting``: runs the server in a container. See ``README.md`` for the settings."""

from __future__ import annotations

import asyncio
import logging
import os
import resource
import sys

from maximus_server.settings import BadSettings

from .config import Hosting
from .engines import EngineGone
from .server import listen_for_the_end, run

log = logging.getLogger("maximus.hosting")


def main() -> int:
    """Entry point. 0 after an orderly end, 1 if a part failed, 2 for a wrong setting."""
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # The memory of this program and of the model holds pictures and words. A crash must not write it to a disk.
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        hosting = Hosting.from_env(os.environ)
        asyncio.run(_serve(hosting))
    except BadSettings as bad:
        print(f"maximus-hosting: {bad}", file=sys.stderr)
        return 2
    except (EngineGone, ExceptionGroup, OSError, RuntimeError) as error:
        log.error("stopped, because a part failed: %s", _reason(error))
        return 1
    return 0


def _reason(error: BaseException) -> str:
    """Our own words, or only the kind of an error whose text could hold something else."""
    while isinstance(error, ExceptionGroup):
        error = error.exceptions[0]
    return str(error) if isinstance(error, EngineGone) else type(error).__name__


async def _serve(hosting: Hosting) -> None:
    stopped = asyncio.Event()
    listen_for_the_end(stopped)
    await run(hosting, os.environ, stopped)
    log.info("stopped")


if __name__ == "__main__":
    raise SystemExit(main())
