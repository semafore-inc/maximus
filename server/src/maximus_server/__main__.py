"""``maximus-server``: runs the live server."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import sys

from . import door
from .app import MaximusAgent, build_agent
from .demo import demo_model
from .models.making import model_from
from .models.profile import DEFAULT, read_profile
from .newer import NeedsNewerSemafore
from .recognisers import recogniser_from
from .runtime import Options
from .settings import BadSettings, Door, Settings, SpeechSettings, is_only_here
from .speech import LiveSpeech, SpeechSource, transcriber_of

PORT = 8765
log = logging.getLogger("maximus")


def speech_from(settings: SpeechSettings | None) -> SpeechSource | None:
    """The source of words for the microphone. Without one, the app is told that people can only type."""
    if settings is None:
        log.info("no speech recogniser is set, so people can only type. MAXIMUS_SPEECH_URL sets one")
        return None
    recogniser = recogniser_from(settings)
    if settings.is_open_to_others:
        log.warning("MAXIMUS_SPEECH_URL has no encryption, so others on the way can hear what people say")
    try:
        return LiveSpeech(transcriber_of(recogniser))
    except NeedsNewerSemafore as older:
        log.warning("MAXIMUS_SPEECH_URL is not used, so people can only type: %s", older)
        return None


def agent_from(settings: Settings, speech: SpeechSource | None = None) -> MaximusAgent:
    """The agent for these settings."""
    profile = read_profile(settings.model_file) if settings.model_file else DEFAULT
    model = model_from(profile, settings.model, settings.model_url, api_key=settings.model_key)
    check = None
    if settings.check_model and settings.check_model_url:
        special = read_profile(settings.check_model_file) if settings.check_model_file else DEFAULT
        check = model_from(
            special, settings.check_model, settings.check_model_url, api_key=settings.check_model_key
        )
    options = Options(read_ahead=settings.read_ahead, watch=settings.watch_minutes * 60.0)
    return build_agent(model, check_model=check, speech=speech, options=options)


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
        settings = None if args.demo else Settings.from_env(os.environ)
        speech = speech_from(SpeechSettings.from_env(os.environ))
        agent = agent_from(settings, speech) if settings else build_agent(demo_model(), speech=speech)
    except BadSettings as bad:
        print(f"maximus-server: {bad}", file=sys.stderr)
        return 2
    if entry.allow_everyone and not is_only_here(host):
        log.warning("everybody who can reach this server can use it")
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
