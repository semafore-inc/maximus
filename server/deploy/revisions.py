#!/usr/bin/env python3
"""Asks a running Maximus server which revisions it runs, and prints them.

    python3 server/deploy/revisions.py maximus.example.com --my-own-server
    python3 server/deploy/revisions.py ws://127.0.0.1:8765 --my-own-server --commit "$(git rev-parse HEAD)"

It connects like an app, reads ``maximus.ready`` and leaves, so it takes one place of the server for a moment and asks
no model anything. **Run it only against a server that is yours**: that is what ``--my-own-server`` says.

The token comes from ``MAXIMUS_TOKEN``, or is asked for with ``--ask-for-token``. It is never an argument, because
every program on a computer can read those. A server that lets people in with a sign-in instead of a token cannot be
asked this way: there, the About section of the app's settings shows the same.

It needs ``semafore``, as the server does, and the source of the server next to it.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import subprocess
import sys
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from maximus_server import messages as m  # noqa: E402
from maximus_server import revisions  # noqa: E402
from maximus_server.settings import is_only_here  # noqa: E402

#: What the server asks of a device before it answers.
NEEDS = ("text.control", "app.events", "video.input")
SECONDS = 20.0
#: What only this connection is for, and what is like a password.
NOT_SHOWN = ("resume", "epoch", "resumed")

Ask = Callable[[str, str | None], Coroutine[Any, Any, Mapping[str, Any]]]


def address(given: str) -> str:
    """The address as the app completes it: encrypted, and at ``/agent``."""
    given = given.strip()
    parts = urlsplit(given if "://" in given else f"wss://{given}")
    scheme = {"https": "wss", "http": "ws"}.get(parts.scheme, parts.scheme)
    if scheme not in ("ws", "wss") or not parts.hostname or parts.username or parts.password or parts.query:
        raise ValueError("give the address of the server, such as maximus.example.com, without a name or a key in it")
    return f"{scheme}://{parts.netloc}{parts.path if parts.path not in ('', '/') else '/agent'}"


async def ask(url: str, token: str | None) -> Mapping[str, Any]:
    """Connects like an app, and returns what the server answers to its greeting."""
    from semafore.client import connect_agent

    headers = {"Authorization": f"Bearer {token}"} if token else None
    async with asyncio.timeout(SECONDS):
        conn = await connect_agent(url, headers=headers, required=NEEDS)
        try:
            conn.send_json({"v": m.VERSION, "epoch": 1}, track=m.HELLO_TRACK)
            async for frame in conn:
                if frame.get("type") == "app.event" and frame["payload"].get("topic") == m.READY:
                    data = frame["payload"].get("data")
                    return data if isinstance(data, Mapping) else {}
        finally:
            conn.close()
    raise ConnectionError("the server ended the connection before it answered")


def checkout() -> str | None:
    """The commit of the checkout that this script is in."""
    try:
        done = subprocess.run(
            ["git", "-C", str(HERE), "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True, text=True, check=False,
        )  # fmt: skip
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _fail(text: str, code: int) -> int:
    print(f"revisions.py: {text}", file=sys.stderr)
    return code


def main(argv: list[str] | None = None, *, env: Mapping[str, str] | None = None, ask: Ask = ask) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server", help="the address of your server, such as maximus.example.com")
    parser.add_argument("--my-own-server", action="store_true", help="say that this server is yours. Needed")
    parser.add_argument("--ask-for-token", action="store_true", help="ask for the token, instead of MAXIMUS_TOKEN")
    parser.add_argument("--commit", help="compare with this commit (default: the one of this checkout)")
    parser.add_argument("--json", action="store_true", help="print what the server said, as it came")
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    if not args.my_own_server:
        return _fail("add --my-own-server if this server is yours. Ask nobody else's", 2)
    try:
        url = address(args.server)
    except ValueError as wrong:
        return _fail(str(wrong), 2)
    token = getpass.getpass("The token of the server: ").strip() if args.ask_for_token else None
    token = token or env.get("MAXIMUS_TOKEN", "").strip() or None
    if token and url.startswith("ws://") and not is_only_here(urlsplit(url).hostname or ""):
        return _fail("this address has no encryption, so others on the way could read the token. Use wss://", 2)
    try:
        ready = asyncio.run(ask(url, token))
    except (OSError, RuntimeError, TimeoutError) as error:  # a refusal is a RuntimeError of semafore
        return _fail(f"{urlsplit(url).hostname} did not answer: {type(error).__name__}", 1)
    shown = {key: value for key, value in ready.items() if key not in NOT_SHOWN}
    if args.json:
        print(json.dumps(shown, indent=2, sort_keys=True))
        return 0
    print("\n".join(revisions.report(shown)))
    commit = args.commit or checkout()
    told = shown.get("revisions")
    if commit and isinstance(told, Mapping):
        revision = told.get("revision")
        print(revisions.compared(revision if isinstance(revision, str) else None, commit) + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
