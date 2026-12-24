"""``maximus-server``: runs the live server."""

from __future__ import annotations

import argparse
import logging
import os
import sys

import semafore as sf

from .app import build_agent
from .demo import demo_model
from .models.vllm import VllmModel
from .settings import BadSettings, Settings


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
        agent = build_agent(demo_model()) if args.demo else agent_from(Settings.from_env(os.environ))
    except BadSettings as bad:
        print(f"maximus-server: {bad}", file=sys.stderr)
        return 2
    sf.run(agent, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
