"""``python3 -m maximus_signin``: runs the service. ``block`` and ``allow`` shut a person out or let them in again."""

from __future__ import annotations

import argparse
import logging
import os
import sys

import uvicorn

from .config import BadSettings, folder, service_from
from .store import Store

#: More at once are sent away, before they can use up the memory.
CONNECTIONS = 500


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="maximus-signin", description=__doc__)
    parser.add_argument("do", nargs="?", choices=("serve", "block", "allow"), default="serve")
    parser.add_argument("email", nargs="?", help="for block and allow")
    args = parser.parse_args(argv)
    if (args.do == "serve") != (args.email is None):
        parser.error("block and allow need an address, and serve takes none")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.do != "serve":
        met = Store(folder(os.environ)).block(args.email, args.do == "block")
        print(f"{args.do}: {met} known people. Open sessions end within seconds" if args.do == "block" else "allowed")
        return 0
    try:
        app = service_from(os.environ).app()
    except (BadSettings, ValueError, OSError) as bad:
        print(f"maximus-signin: {bad}", file=sys.stderr)
        return 2
    host, port = os.environ.get("MAXIMUS_LISTEN", "0.0.0.0"), int(os.environ.get("PORT", "8770"))  # noqa: S104
    # No list of requests: it would hold the addresses of people.
    # uvicorn reads FORWARDED_ALLOW_IPS: which proxies may say from which address a request comes.
    uvicorn.run(
        app,
        host=host,
        port=port,
        limit_concurrency=CONNECTIONS,
        access_log=False,
        log_level="warning",
        server_header=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
