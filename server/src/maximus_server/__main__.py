"""``maximus-server``: runs the live server."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import sys

import semafore as sf

from . import door
from .app import build_agent
from .demo import demo_model
from .models.vllm import VllmModel
from .settings import BadSettings, Door, Settings

PORT = 8765


def agent_from(settings: Settings) -> sf.Agent:
    """The agent for these settings."""
    model = VllmModel(settings.model, settings.model_url, api_key=settings.model_key)
    check = None
    if settings.check_model and settings.check_model_url:
        check = VllmModel(settings.check_model, settings.check_model_url, api_key=settings.check_model_key)
    return build_agent(model, check_model=check)


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="maximus-server", description=__doc__)
    parser.add_argument("--demo", action="store_true", help="use a stand-in instead of a model")
    parser.add_argument("--host", help="default: SEMAFORE_HOST, or 127.0.0.1")
    parser.add_argument("--port", type=int, help="default: PORT, or 8765")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        host = args.host or os.environ.get("SEMAFORE_HOST", "").strip() or "127.0.0.1"
        port = args.port if args.port is not None else _port(os.environ.get("PORT", ""))
        entry = Door.from_env(os.environ)
        door.check(host, entry)
        agent = build_agent(demo_model()) if args.demo else agent_from(Settings.from_env(os.environ))
    except BadSettings as bad:
        print(f"maximus-server: {bad}", file=sys.stderr)
        return 2
    if entry.allow_everyone and not door.is_only_here(host):
        logging.getLogger("maximus").warning("everybody who can reach this server can use it")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(door.serve(agent, host, port, entry))
    return 0


def _port(text: str) -> int:
    if not text.strip():
        return PORT
    if not text.strip().isdigit():
        raise BadSettings("PORT must be a number")
    return int(text)


if __name__ == "__main__":
    raise SystemExit(main())
